"""Build neighborhood guide chunks from openly licensed sources.

Keeps the hand-curated chunks in guides_chunks.json and (re)generates additional ones from:
  * Wikivoyage Bangalore district guides (CC BY-SA 4.0): paragraphs that mention an area or
    its landmarks, grouped by section (Eat, Drink, Get around, See, Do, Buy, Stay safe).
  * OpenStreetMap via the app's MCP server (ODbL): counts and example names of schools,
    hospitals, parks, police stations, food places and metro stations around each area.

Every generated chunk records its source URL, licence, retrieval date and
"generated_by": "build_guides", so re-running replaces only what this script made.

Usage (from the project root):
    python -m scripts.build_guides            # Wikivoyage + OpenStreetMap
    python -m scripts.build_guides --no-osm   # Wikivoyage only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import sys
from datetime import date
from pathlib import Path

import httpx

GUIDES_PATH = Path(__file__).resolve().parent.parent / "data" / "neighborhood_guides" / "guides_chunks.json"
USER_AGENT = "PropertyScoutGuideBuilder/1.0 (educational demo project)"
GENERATED_BY = "build_guides"
MAX_CHUNK_CHARS = 900

AREAS: dict[str, dict] = {
    "Koramangala": {
        "slug": "koramangala",
        "center": (12.9352, 77.6245),
        "pattern": re.compile(r"koramangala|forum mall|nexus mall|sony world", re.I),
    },
    "Indiranagar": {
        "slug": "indiranagar",
        "center": (12.9784, 77.6408),
        "pattern": re.compile(r"indira\s?nagar|100 (?:feet|ft\.?) road|cmh road|12th main", re.I),
    },
    "HSR Layout": {
        "slug": "hsr-layout",
        "center": (12.9116, 77.6389),
        "pattern": re.compile(r"hsr|agara lake|27th main", re.I),
    },
}
WIKIVOYAGE_ARTICLES = ["Bangalore/East", "Bangalore/South", "Bangalore/Central"]
SECTION_TOPICS = {
    "eat": "food",
    "drink": "nightlife",
    "get around": "transit",
    "get in": "transit",
    "see": "things to do",
    "do": "things to do",
    "buy": "shopping",
    "stay safe": "safety",
    "learn": "education",
    "understand": "character",
}

_PII_PATTERNS = [
    re.compile(r"\+?\d[\d\s\-()]{8,}\d"),  # phone numbers
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),  # emails
    re.compile(r"https?://\S+|www\.\S+"),  # links
    re.compile(r"\b(?:flat|door|apt)\s*(?:no\.?|#)?\s*[A-Za-z0-9-]+\b", re.I),
]


def _clean(text: str) -> str:
    for pattern in _PII_PATTERNS:
        text = pattern.sub("", text)
    text = re.sub(r"\(updated [A-Za-z]{3} \d{4}\)", "", text)  # Wikivoyage listing edit dates
    text = re.sub(r"^\d+\s+(?=[A-Z])", "", text)  # listing numbers ("4 Oasis Centre")
    text = text.replace("☏", "")
    text = re.sub(r"\(\s*[,;]?\s*\)", "", text)
    text = re.sub(r"\s+([,.;:])", r"\1", text)
    return re.sub(r"\s{2,}", " ", text).strip(" ,;")


# ---- Wikivoyage --------------------------------------------------------------------------


def fetch_extract(client: httpx.Client, site: str, title: str) -> str:
    resp = client.get(
        f"https://{site}/w/api.php",
        params={"action": "query", "prop": "extracts", "explaintext": 1, "titles": title, "format": "json", "redirects": 1},
    )
    resp.raise_for_status()
    page = next(iter(resp.json()["query"]["pages"].values()))
    return page.get("extract", "")


def wikivoyage_chunks(client: httpx.Client, today: str) -> list[dict]:
    collected: dict[tuple[str, str], list[tuple[str, str]]] = {}  # (area, top section) -> [(title, paragraph)]
    for title in WIKIVOYAGE_ARTICLES:
        text = fetch_extract(client, "en.wikivoyage.org", title)
        section = "Understand"
        for line in text.split("\n"):
            line = line.strip()
            heading = re.fullmatch(r"(=+)\s*(.*?)\s*=+", line)
            if heading:
                if len(heading.group(1)) == 2:
                    section = heading.group(2)
                continue
            if len(line) < 40 or section.lower() == "sleep":
                continue
            for area, cfg in AREAS.items():
                if cfg["pattern"].search(line):
                    para = _clean(line)
                    if para and para not in [p for _, p in collected.get((area, section), [])]:
                        collected.setdefault((area, section), []).append((title, para))

    chunks: list[dict] = []
    for area, cfg in AREAS.items():
        n = 0
        for (a, section), paras in sorted(collected.items()):
            if a != area:
                continue
            buf, source = "", paras[0][0]
            pieces: list[tuple[str, str]] = []
            for title, para in paras:
                if buf and len(buf) + len(para) + 1 > MAX_CHUNK_CHARS:
                    pieces.append((source, buf))
                    buf, source = "", title
                buf = f"{buf} {para}".strip()
            if buf:
                pieces.append((source, buf))
            for source_title, body in pieces:
                n += 1
                chunks.append(
                    {
                        "chunk_id": f"{cfg['slug']}-voyage-{n:02d}",
                        "neighborhood": area,
                        "topic": SECTION_TOPICS.get(section.lower(), "character"),
                        "source_title": f"{source_title} — Wikivoyage",
                        "source_url": f"https://en.wikivoyage.org/wiki/{source_title.replace(' ', '_')}",
                        "section_heading": section,
                        "retrieved_at": today,
                        "license": "CC BY-SA 4.0",
                        "generated_by": GENERATED_BY,
                        "text": body[: MAX_CHUNK_CHARS + 200],
                    }
                )
    return chunks


# ---- OpenStreetMap via MCP ---------------------------------------------------------------

OSM_GROUPS: list[tuple[str, str, list[tuple[str, str, str]]]] = [
    (
        "Education and health",
        "amenities",
        [
            ("amenity", "school", "schools"),
            ("amenity", "college", "colleges"),
            ("amenity", "kindergarten", "kindergartens"),
            ("amenity", "hospital", "hospitals"),
            ("amenity", "clinic", "clinics"),
            ("amenity", "pharmacy", "pharmacies"),
        ],
    ),
    (
        "Daily needs and food",
        "amenities",
        [
            ("shop", "supermarket", "supermarkets"),
            ("shop", "convenience", "convenience stores"),
            ("amenity", "restaurant", "restaurants"),
            ("amenity", "cafe", "cafes"),
            ("amenity", "bar", "bars"),
            ("amenity", "pub", "pubs"),
            ("amenity", "bank", "banks"),
        ],
    ),
    (
        "Parks, fitness and public safety",
        "amenities",  # lists facilities, not safety evidence; the UI's Safety line must not show it
        [
            ("leisure", "park", "parks"),
            ("leisure", "playground", "playgrounds"),
            ("leisure", "fitness_centre", "gyms"),
            ("leisure", "sports_centre", "sports centres"),
            ("amenity", "police", "police stations"),
            ("amenity", "fire_station", "fire stations"),
        ],
    ),
]
OSM_RADIUS_M = 1500
METRO_RADIUS_M = 3000


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return int(round(2 * r * math.asin(math.sqrt(a))))


async def osm_chunks(today: str) -> list[dict]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "backend.osm_mcp_launcher"], cwd=str(GUIDES_PATH.parents[2])
    )
    chunks: list[dict] = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            async def nearby(lat: float, lon: float, radius: int, categories: list[str]) -> dict:
                res = await asyncio.wait_for(
                    session.call_tool(
                        "find_nearby_places",
                        arguments={"latitude": lat, "longitude": lon, "radius": radius, "categories": categories, "limit": 5000},
                    ),
                    timeout=240,
                )
                text = "".join(getattr(c, "text", "") for c in res.content)
                if not text.startswith("{"):
                    raise RuntimeError(text[:200])
                return json.loads(text).get("categories", {})

            for area, cfg in AREAS.items():
                lat, lon = cfg["center"]
                try:
                    places = await nearby(lat, lon, OSM_RADIUS_M, ["amenity", "leisure", "shop"])
                    rail = await nearby(lat, lon, METRO_RADIUS_M, ["railway"])
                except Exception as exc:
                    print(f"  OSM skipped for {area}: {type(exc).__name__}: {exc}", file=sys.stderr)
                    continue
                n = 0
                for heading, topic, kinds in OSM_GROUPS:
                    parts = []
                    for cat, sub, label in kinds:
                        items = (places.get(cat) or {}).get(sub) or []
                        if not items:
                            continue
                        names = [i.get("name") for i in items if i.get("name") and i.get("name") != "Unnamed"]
                        examples = f" (for example {', '.join(dict.fromkeys(names[:4]))})" if names else ""
                        parts.append(f"{len(items)} {label}{examples}")
                    if not parts:
                        continue
                    n += 1
                    chunks.append(
                        _osm_chunk(cfg, area, n, topic, heading, today,
                                   f"OpenStreetMap lists the following within about {OSM_RADIUS_M / 1000:g} km of central "
                                   f"{area}: " + "; ".join(parts) + ". Counts include only places mapped in OpenStreetMap.")
                    )
                stations = []
                for item in (rail.get("railway") or {}).get("station", []):
                    tags = item.get("tags") or {}
                    if tags.get("station") in ("subway", "light_rail") or "metro" in str(tags.get("network", "")).lower():
                        dist = _haversine_m(lat, lon, float(item["latitude"]), float(item["longitude"]))
                        stations.append((dist, item.get("name") or "Metro station", tags.get("network", "")))
                if stations:
                    n += 1
                    listed = "; ".join(f"{name} ({d / 1000:.1f} km)" for d, name, _ in sorted(set(stations))[:5])
                    chunks.append(
                        _osm_chunk(cfg, area, n, "transit", "Metro stations nearby", today,
                                   f"Metro stations within about {METRO_RADIUS_M / 1000:g} km of central {area} in "
                                   f"OpenStreetMap, with straight-line distance: {listed}.")
                    )
                else:
                    n += 1
                    chunks.append(
                        _osm_chunk(cfg, area, n, "transit", "Metro stations nearby", today,
                                   f"OpenStreetMap lists no metro station within about {METRO_RADIUS_M / 1000:g} km of "
                                   f"central {area}.")
                    )
                print(f"  OSM {area}: {n} chunks")
    return chunks


def _osm_chunk(cfg: dict, area: str, n: int, topic: str, heading: str, today: str, text: str) -> dict:
    lat, lon = cfg["center"]
    return {
        "chunk_id": f"{cfg['slug']}-osm-{n:02d}",
        "neighborhood": area,
        "topic": topic,
        "source_title": "OpenStreetMap",
        "source_url": f"https://www.openstreetmap.org/#map=15/{lat}/{lon}",
        "section_heading": heading,
        "retrieved_at": today,
        "license": "ODbL 1.0 (© OpenStreetMap contributors)",
        "generated_by": GENERATED_BY,
        "text": text,
    }


# ---- main ------------------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--no-osm", action="store_true", help="skip OpenStreetMap chunks")
    args = parser.parse_args()

    existing = json.loads(GUIDES_PATH.read_text(encoding="utf-8"))
    curated = [c for c in existing if c.get("generated_by") != GENERATED_BY]
    previous_osm = [c for c in existing if c.get("generated_by") == GENERATED_BY and "-osm-" in c["chunk_id"]]
    today = date.today().isoformat()

    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30) as client:
        voyage = wikivoyage_chunks(client, today)
    print(f"Wikivoyage: {len(voyage)} chunks")

    osm: list[dict] = []
    if not args.no_osm:
        osm = asyncio.run(osm_chunks(today))
        if not osm and previous_osm:
            print("OSM unavailable; keeping the previous OpenStreetMap chunks")
            osm = previous_osm
    else:
        osm = previous_osm

    out = curated + voyage + osm
    GUIDES_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    by_area: dict[str, int] = {}
    for c in out:
        by_area[c["neighborhood"]] = by_area.get(c["neighborhood"], 0) + 1
    print(f"Wrote {len(out)} chunks ({len(curated)} curated, {len(voyage)} Wikivoyage, {len(osm)} OSM): {by_area}")


if __name__ == "__main__":
    os.chdir(GUIDES_PATH.parents[2])
    main()
