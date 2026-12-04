"""Launch osm-mcp-server with Overpass fixes: a User-Agent, retries, and endpoint failover.

* overpass-api.de rejects aiohttp's default User-Agent with HTTP 406, and osm-mcp-server
  only sets a User-Agent on its Nominatim calls, so every Overpass-backed tool fails.
* The public instance often answers 429/502/503/504 when its query slots are full, and
  may refuse connections from a client that has sent many queries.

This wrapper patches aiohttp.ClientSession before the server starts, then runs the
unmodified osm-mcp-server over stdio. Overpass requests rotate through
OSM_OVERPASS_URLS (comma-separated) on connection errors, busy statuses, or non-JSON
200 responses (some mirrors return an HTML error page with status 200).

Nothing may be printed to stdout here: stdout is the MCP transport.
"""

from __future__ import annotations

import asyncio
import os
import sys
import warnings

import aiohttp

USER_AGENT = os.getenv("OSM_USER_AGENT", "OSM-MCP-Server/1.0")
DEFAULT_OVERPASS = "https://overpass-api.de/api/interpreter"
OVERPASS_URLS = [
    u.strip()
    for u in os.getenv(
        "OSM_OVERPASS_URLS",
        f"{DEFAULT_OVERPASS},https://overpass.kumi.systems/api/interpreter,"
        "https://overpass.private.coffee/api/interpreter",
    ).split(",")
    if u.strip()
]
RETRY_STATUSES = {406, 429, 502, 503, 504}
MAX_ATTEMPTS = int(os.getenv("OSM_OVERPASS_ATTEMPTS", "6"))
FIRST_BACKOFF_SEC = 2.0

_BaseSession = aiohttp.ClientSession


def _log(msg: str) -> None:
    print(f"[osm-launcher] {msg}", file=sys.stderr, flush=True)


async def _is_usable(resp: aiohttp.ClientResponse) -> bool:
    if resp.status in RETRY_STATUSES:
        return False
    if resp.status == 200 and "json" not in (resp.headers.get("Content-Type") or ""):
        await resp.read()  # mirrors may send an HTML error page with 200
        return False
    return True


with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)

    class _PatchedSession(_BaseSession):
        def __init__(self, *args, **kwargs):
            headers = dict(kwargs.pop("headers", None) or {})
            headers.setdefault("User-Agent", USER_AGENT)
            super().__init__(*args, headers=headers, **kwargs)

        async def _request(self, method, url, *args, **kwargs):
            if str(url) != DEFAULT_OVERPASS:
                return await super()._request(method, url, *args, **kwargs)

            delay = FIRST_BACKOFF_SEC
            last_exc: Exception | None = None
            resp = None
            for attempt in range(MAX_ATTEMPTS):
                endpoint = OVERPASS_URLS[attempt % len(OVERPASS_URLS)]
                try:
                    resp = await super()._request(method, endpoint, *args, **kwargs)
                    if await _is_usable(resp) or attempt == MAX_ATTEMPTS - 1:
                        return resp
                    _log(f"{endpoint} -> {resp.status}, trying next")
                    resp.release()
                except aiohttp.ClientError as exc:
                    last_exc = exc
                    _log(f"{endpoint} -> {type(exc).__name__}, trying next")
                # Back off once per full pass over the endpoints.
                if (attempt + 1) % len(OVERPASS_URLS) == 0:
                    await asyncio.sleep(delay)
                    delay *= 2
            if resp is not None:
                return resp
            raise last_exc or RuntimeError("All Overpass endpoints failed")


def main() -> None:
    aiohttp.ClientSession = _PatchedSession  # type: ignore[misc]
    from osm_mcp_server import main as osm_main

    osm_main()


if __name__ == "__main__":
    main()
