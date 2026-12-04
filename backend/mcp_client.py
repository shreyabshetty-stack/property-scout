"""OpenStreetMap MCP client over stdio: concurrent calls, per-listing SQLite cache, background fill.

Every metro and amenity fact comes from osm-mcp-server's `find_nearby_places` tool. The
public Overpass API behind it often takes 20-40 s per query, so:

* snapshots are cached per listing (coordinates never change; the commute point only
  adds a note and is not part of the key),
* all listings are pre-warmed in the background at startup,
* an interactive cache miss waits at most `live_timeout_sec`; the fetch keeps running
  in the background and fills the cache for the next request.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import shlex
import time
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.models import Listing, MCPTrace, MetroInfo, OSMSnapshot
from backend.storage import SQLiteStorage

logger = logging.getLogger("property_scout.osm")

STARTUP_TIMEOUT_SEC = 15.0
TOOL_TIMEOUT_SEC = float(os.getenv("OSM_TOOL_TIMEOUT_SEC", "240"))
LIVE_TIMEOUT_SEC = float(os.getenv("OSM_LIVE_TIMEOUT_SEC", "6"))
# Overpass allows roughly two concurrent queries per client IP.
MAX_CONCURRENT_CALLS = int(os.getenv("OSM_MAX_CONCURRENT", "2"))
PREWARM_ROUNDS = int(os.getenv("OSM_PREWARM_ROUNDS", "5"))
PREWARM_RETRY_DELAY_SEC = float(os.getenv("OSM_PREWARM_RETRY_DELAY_SEC", "60"))
WALK_SPEED_M_PER_MIN = 80.0
METRO_SEARCH_RADIUS_M = 2500
AMENITY_RADIUS_M = 500
SNAPSHOT_TOOL = "find_nearby_places"

# Amenity subcategories worth surfacing to a renter, in display priority order.
RENTER_AMENITIES: tuple[tuple[str, str], ...] = (
    ("shop", "supermarket"),
    ("amenity", "pharmacy"),
    ("amenity", "hospital"),
    ("amenity", "clinic"),
    ("shop", "convenience"),
    ("leisure", "fitness_centre"),
    ("leisure", "park"),
    ("amenity", "school"),
    ("amenity", "cafe"),
    ("amenity", "restaurant"),
    ("amenity", "bank"),
    ("amenity", "atm"),
)


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return int(round(2 * r * math.asin(math.sqrt(a))))


def _cache_key(listing: Listing) -> str:
    return f"{listing.listing_id}:snapshot:v2:{listing.latitude:.5f},{listing.longitude:.5f}"


class OpenStreetMapMCPClient:
    """Managed stdio MCP client for jagan-shanmugam/open-streetmap-mcp."""

    def __init__(
        self,
        storage: SQLiteStorage,
        timeout_sec: float = TOOL_TIMEOUT_SEC,
        live_timeout_sec: float = LIVE_TIMEOUT_SEC,
    ) -> None:
        self.storage = storage
        self.timeout_sec = timeout_sec
        self.live_timeout_sec = live_timeout_sec
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_CALLS)
        self._inflight: dict[str, asyncio.Task[OSMSnapshot]] = {}
        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self.available_tools: list[str] = []
        self.tool_specs: dict[str, Any] = {}

    async def start(self) -> None:
        """Spawn open-streetmap-mcp subprocess if configured; degrade gracefully on error."""
        cmd = os.getenv("OSM_MCP_COMMAND", "").strip()
        if not cmd:
            return
        args = shlex.split(os.getenv("OSM_MCP_ARGS", ""))
        params = StdioServerParameters(command=cmd, args=args, cwd=os.getcwd())
        try:
            self._exit_stack = AsyncExitStack()
            read, write = await asyncio.wait_for(
                self._exit_stack.enter_async_context(stdio_client(params)),
                timeout=STARTUP_TIMEOUT_SEC,
            )
            self._session = await self._exit_stack.enter_async_context(ClientSession(read, write))
            await asyncio.wait_for(self._session.initialize(), timeout=STARTUP_TIMEOUT_SEC)
            tools_resp = await asyncio.wait_for(self._session.list_tools(), timeout=STARTUP_TIMEOUT_SEC)
            self.available_tools = [t.name for t in tools_resp.tools]
            self.tool_specs = {t.name: t for t in tools_resp.tools}
        except Exception:
            await self.stop()

    async def stop(self) -> None:
        """Cancel background fetches and shut down the MCP stdio subprocess."""
        for task in self._inflight.values():
            task.cancel()
        self._inflight.clear()
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            except Exception:
                pass
        self._exit_stack = None
        self._session = None

    async def _call_tool(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if self._session is None:
            raise RuntimeError("OSM MCP session is not connected")
        async with self._slots:
            return await asyncio.wait_for(
                self._session.call_tool(tool_name, arguments=arguments),
                timeout=self.timeout_sec,
            )

    async def call_tool_text(self, tool_name: str, arguments: dict[str, Any], timeout_sec: float = 45.0) -> str:
        """Call any MCP tool for the agent and return its text output (raises on failure)."""
        if self._session is None or tool_name not in self.available_tools:
            raise RuntimeError(f"MCP tool {tool_name} is not available")
        async with self._slots:
            raw = await asyncio.wait_for(self._session.call_tool(tool_name, arguments=arguments), timeout=timeout_sec)
        text = "\n".join(getattr(c, "text", "") for c in getattr(raw, "content", []) or []).strip()
        if getattr(raw, "isError", False) or text.startswith("Error executing tool"):
            raise RuntimeError(text[:300] or "MCP tool error")
        return text

    @staticmethod
    def _result_json(raw_res: Any) -> dict[str, Any]:
        text = "\n".join(getattr(c, "text", "") for c in getattr(raw_res, "content", []) or []).strip()
        if not text or text.startswith("Error executing tool"):
            raise RuntimeError(text or "Empty OpenStreetMap MCP response")
        data = json.loads(text)
        if not isinstance(data, dict):
            raise RuntimeError("Unexpected OpenStreetMap MCP response shape")
        return data

    async def _fetch_snapshot(self, listing: Listing) -> OSMSnapshot:
        """Query OSM for metro stations and renter amenities around a listing, then cache it."""
        lat, lon = listing.latitude, listing.longitude
        metro_raw, amenity_raw = await asyncio.gather(
            self._call_tool(
                SNAPSHOT_TOOL,
                {
                    "latitude": lat,
                    "longitude": lon,
                    "radius": METRO_SEARCH_RADIUS_M,
                    "categories": ["railway"],
                    "limit": 300,
                },
            ),
            self._call_tool(
                SNAPSHOT_TOOL,
                {
                    "latitude": lat,
                    "longitude": lon,
                    "radius": AMENITY_RADIUS_M,
                    "categories": ["amenity", "shop", "leisure"],
                    "limit": 500,
                },
            ),
        )
        snapshot = self._build_snapshot(lat, lon, self._result_json(metro_raw), self._result_json(amenity_raw))
        self.storage.set_osm_cache(_cache_key(listing), snapshot.model_dump())
        return snapshot

    @staticmethod
    def _build_snapshot(
        lat: float, lon: float, metro_data: dict[str, Any], amenity_data: dict[str, Any]
    ) -> OSMSnapshot:
        nearest_metro: MetroInfo | None = None
        stations = (metro_data.get("categories") or {}).get("railway", {}).get("station", [])
        for place in stations:
            tags = place.get("tags") or {}
            is_metro = (
                tags.get("station") in ("subway", "light_rail")
                or tags.get("subway") == "yes"
                or "metro" in str(tags.get("network", "")).lower()
            )
            if not is_metro or place.get("latitude") is None or place.get("longitude") is None:
                continue
            dist = _haversine_m(lat, lon, float(place["latitude"]), float(place["longitude"]))
            if nearest_metro is None or dist < nearest_metro.distance_m:
                name = str(place.get("name") or "Metro station")
                if "metro" not in name.lower():
                    name = f"{name} Metro"
                nearest_metro = MetroInfo(
                    name=name,
                    distance_m=dist,
                    walk_min=max(1, round(dist / WALK_SPEED_M_PER_MIN)),
                )

        groups = amenity_data.get("categories") or {}
        amenities = [sub for cat, sub in RENTER_AMENITIES if (groups.get(cat) or {}).get(sub)]

        note = (
            f"Nearest metro is {nearest_metro.distance_m} m away in a straight line (OpenStreetMap)."
            if nearest_metro
            else f"No metro station found within {METRO_SEARCH_RADIUS_M} m in OpenStreetMap."
        )
        return OSMSnapshot(
            status="ok",
            nearest_metro=nearest_metro,
            amenities_within_500m=amenities[:6],
            commute_note=note,
        )

    def _start_fetch(self, listing: Listing) -> asyncio.Task[OSMSnapshot]:
        """Return the in-flight fetch for a listing, starting one if needed."""
        lid = listing.listing_id
        task = self._inflight.get(lid)
        if task is None or task.done():
            task = asyncio.create_task(self._fetch_snapshot(listing))
            self._inflight[lid] = task
            started = time.perf_counter()

            def _done(t: asyncio.Task[OSMSnapshot]) -> None:
                if self._inflight.get(lid) is t:
                    self._inflight.pop(lid, None)
                if t.cancelled():
                    return
                secs = time.perf_counter() - started
                if t.exception() is not None:
                    exc = t.exception()
                    logger.warning("OSM snapshot failed listing=%s after %.1fs: %s: %s", lid, secs, type(exc).__name__, str(exc)[:200])
                else:
                    logger.info("OSM snapshot cached listing=%s in %.1fs", lid, secs)

            task.add_done_callback(_done)
        return task

    async def get_snapshot(
        self,
        listing: Listing,
        commute_point: str | None = None,
        radius_m: int = 3000,
    ) -> tuple[OSMSnapshot, MCPTrace]:
        """Return cached or live OSM snapshot for a listing, never fabricating distances."""
        t0 = time.perf_counter()

        def _trace(status: str, cached: bool, tool: str = SNAPSHOT_TOOL) -> MCPTrace:
            return MCPTrace(
                tool_name=tool,
                listing_id=listing.listing_id,
                status=status,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                cached=cached,
            )

        cached = self.storage.get_osm_cache(_cache_key(listing))
        if cached is not None:
            return self._with_commute(OSMSnapshot.model_validate(cached), commute_point), _trace("ok", True, "osm_cache")

        if self._session is None or SNAPSHOT_TOOL not in self.available_tools:
            return (
                OSMSnapshot(status="unavailable", error="Live OpenStreetMap MCP data is unavailable for this listing."),
                _trace("unavailable", False, SNAPSHOT_TOOL if self.available_tools else "open-streetmap-mcp"),
            )

        task = self._start_fetch(listing)
        try:
            snapshot = await asyncio.wait_for(asyncio.shield(task), timeout=self.live_timeout_sec)
            return self._with_commute(snapshot, commute_point), _trace("ok", False)
        except asyncio.TimeoutError:
            return (
                OSMSnapshot(
                    status="unavailable",
                    error="OpenStreetMap is still loading data for this listing; ask again in a minute.",
                ),
                _trace("pending", False),
            )
        except Exception as exc:
            return (
                OSMSnapshot(status="unavailable", error=f"OpenStreetMap MCP call failed: {type(exc).__name__}"),
                _trace("error", False),
            )

    @staticmethod
    def _with_commute(snapshot: OSMSnapshot, commute_point: str | None) -> OSMSnapshot:
        if not commute_point:
            return snapshot
        note = " ".join(n for n in [snapshot.commute_note, f"Checked relative to {commute_point}."] if n)
        return snapshot.model_copy(update={"commute_note": note})

    async def prewarm_listings(self, listings: list[Listing]) -> None:
        """Fill the cache for every listing in the background, at most MAX_CONCURRENT_CALLS at a time."""
        for attempt in range(PREWARM_ROUNDS):
            if self._session is None:
                return
            missing = [item for item in listings if self.storage.get_osm_cache(_cache_key(item)) is None]
            if not missing:
                return
            if attempt:
                logger.info("OSM prewarm round %d: %d listing(s) still uncached", attempt + 1, len(missing))
            await asyncio.gather(*(self._start_fetch(item) for item in missing), return_exceptions=True)
            if attempt + 1 < PREWARM_ROUNDS:
                await asyncio.sleep(PREWARM_RETRY_DELAY_SEC)
