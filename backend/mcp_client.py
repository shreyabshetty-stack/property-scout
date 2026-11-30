"""OpenStreetMap MCP client over stdio with asyncio.Lock, 5s timeout, and SQLite caching."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import time
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.models import Listing, MCPTrace, MetroInfo, OSMSnapshot
from backend.storage import SQLiteStorage

DEFAULT_TIMEOUT_SEC = 2.5
WALK_SPEED_M_PER_MIN = 80.0


class OpenStreetMapMCPClient:
    """Managed stdio MCP client for jagan-shanmugam/open-streetmap-mcp."""

    def __init__(self, storage: SQLiteStorage, timeout_sec: float = DEFAULT_TIMEOUT_SEC) -> None:
        self.storage = storage
        self.timeout_sec = timeout_sec
        self._lock = asyncio.Lock()
        self._exit_stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self.available_tools: list[str] = []

    async def start(self) -> None:
        """Spawn open-streetmap-mcp subprocess if configured; degrade gracefully on error."""
        cmd = os.getenv("OSM_MCP_COMMAND", "").strip()
        if not cmd:
            return
        args = shlex.split(os.getenv("OSM_MCP_ARGS", ""))
        params = StdioServerParameters(command=cmd, args=args)
        try:
            self._exit_stack = AsyncExitStack()
            read, write = await asyncio.wait_for(
                self._exit_stack.enter_async_context(stdio_client(params)),
                timeout=self.timeout_sec,
            )
            self._session = await self._exit_stack.enter_async_context(ClientSession(read, write))
            await asyncio.wait_for(self._session.initialize(), timeout=self.timeout_sec)
            tools_resp = await asyncio.wait_for(self._session.list_tools(), timeout=self.timeout_sec)
            self.available_tools = [t.name for t in tools_resp.tools]
        except Exception:
            await self.stop()

    async def stop(self) -> None:
        """Cleanly shut down the MCP stdio subprocess."""
        if self._exit_stack is not None:
            try:
                await self._exit_stack.aclose()
            except Exception:
                pass
        self._exit_stack = None
        self._session = None

    async def _call_tool_locked(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if self._session is None:
            raise RuntimeError("OSM MCP session is not connected")
        async with self._lock:
            return await asyncio.wait_for(
                self._session.call_tool(tool_name, arguments=arguments),
                timeout=self.timeout_sec,
            )

    def _pick_tool(self, candidates: list[str]) -> str | None:
        for name in candidates:
            if name in self.available_tools:
                return name
        return self.available_tools[0] if self.available_tools else None

    async def get_snapshot(
        self,
        listing: Listing,
        commute_point: str | None = None,
        radius_m: int = 3000,
    ) -> tuple[OSMSnapshot, MCPTrace]:
        """Return cached or live OSM snapshot for a listing, never fabricating distances."""
        commute_key = (commute_point or "").strip().lower()
        cache_key = f"{listing.listing_id}:snapshot:{radius_m}:{commute_key}"
        t0 = time.perf_counter()

        cached = self.storage.get_osm_cache(cache_key)
        if cached is not None:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return OSMSnapshot.model_validate(cached), MCPTrace(
                tool_name="osm_cache",
                listing_id=listing.listing_id,
                status="ok",
                latency_ms=latency_ms,
                cached=True,
            )

        tool_name = self._pick_tool(["reverse_geocode", "explore_area", "find_nearby_places"])
        if self._session is None or tool_name is None:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return (
                OSMSnapshot(
                    status="unavailable",
                    error="Live OpenStreetMap MCP data is unavailable for this listing.",
                ),
                MCPTrace(
                    tool_name=tool_name or "open-streetmap-mcp",
                    listing_id=listing.listing_id,
                    status="unavailable",
                    latency_ms=latency_ms,
                    cached=False,
                ),
            )

        try:
            args = (
                {"latitude": listing.latitude, "longitude": listing.longitude}
                if tool_name == "reverse_geocode"
                else {"latitude": listing.latitude, "longitude": listing.longitude, "radius": min(radius_m, 1000)}
            )
            raw_res = await self._call_tool_locked(tool_name, args)
            snapshot = self._parse_mcp_result(raw_res, commute_point)
            if snapshot.status == "unavailable" and "reverse_geocode" in self.available_tools and tool_name != "reverse_geocode":
                raw_geo = await self._call_tool_locked(
                    "reverse_geocode",
                    {"latitude": listing.latitude, "longitude": listing.longitude},
                )
                snapshot = self._parse_mcp_result(raw_geo, commute_point)
                tool_name = "reverse_geocode"
            if snapshot.status == "ok":
                self.storage.set_osm_cache(cache_key, snapshot.model_dump())
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return snapshot, MCPTrace(
                tool_name=tool_name,
                listing_id=listing.listing_id,
                status=snapshot.status,
                latency_ms=latency_ms,
                cached=False,
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return (
                OSMSnapshot(
                    status="unavailable",
                    error=f"OpenStreetMap MCP call failed: {type(exc).__name__}",
                ),
                MCPTrace(
                    tool_name=tool_name,
                    listing_id=listing.listing_id,
                    status="error",
                    latency_ms=latency_ms,
                    cached=False,
                ),
            )

    def _parse_mcp_result(self, raw_res: Any, commute_point: str | None) -> OSMSnapshot:
        """Normalize MCP CallToolResult content into OSMSnapshot."""
        text_parts = [getattr(c, "text", "") for c in getattr(raw_res, "content", [])]
        joined = "\n".join(p for p in text_parts if p).strip()
        if not joined or joined.startswith("Error executing tool"):
            return OSMSnapshot(status="unavailable", error=joined or "Empty OpenStreetMap MCP response")

        nearest_metro: MetroInfo | None = None
        amenities: list[str] = []
        address_note: str | None = None

        try:
            data = json.loads(joined)
            if isinstance(data, dict) and "display_name" in data:
                address_note = f"OSM Address: {data['display_name']}"
            if isinstance(data, dict) and isinstance(data.get("categories"), dict):
                for cat_group, subcats in data["categories"].items():
                    if isinstance(subcats, dict):
                        for sub_name, items in subcats.items():
                            if items and sub_name not in amenities:
                                amenities.append(sub_name)
            places = data if isinstance(data, list) else data.get("places", [])
            for p in places:
                cat = str(p.get("category") or p.get("type") or "").lower()
                dist = int(p.get("distance_m") or p.get("distance") or 0)
                name = str(p.get("name") or cat)
                if any(k in cat for k in ("metro", "subway", "station")) and dist > 0:
                    walk_min = max(1, round(dist / WALK_SPEED_M_PER_MIN))
                    if nearest_metro is None or dist < nearest_metro.distance_m:
                        nearest_metro = MetroInfo(name=name, distance_m=dist, walk_min=walk_min)
                elif dist <= 500 and cat and cat not in amenities:
                    amenities.append(cat)
        except Exception:
            return OSMSnapshot(status="unavailable", error="Unparseable OpenStreetMap MCP response")

        notes = [n for n in [address_note, f"Checked relative to {commute_point}." if commute_point else None] if n]
        return OSMSnapshot(
            status="ok",
            nearest_metro=nearest_metro,
            amenities_within_500m=amenities[:6],
            commute_note=" ".join(notes) if notes else None,
        )

    async def prewarm_listings(self, listings: list[Listing]) -> None:
        """Pre-warm static per-listing OSM snapshots at startup if MCP is connected."""
        if self._session is None:
            return
        for listing in listings:
            await self.get_snapshot(listing, commute_point=None)
