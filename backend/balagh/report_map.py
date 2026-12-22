# Prepare privacy-scoped map markers and hotspot counts from stored report coordinates, plus optional tile settings.
from dataclasses import dataclass
from re import fullmatch
from string import Formatter
from urllib.parse import urlsplit

from sqlalchemy import func, select

from balagh.models import Report

MAP_LIMIT = 1_000
MAP_GRID_SCALE = 200


@dataclass(frozen=True)
class MapTiles:
    url: str = ""
    attribution: str = ""
    origin: str = ""

    @classmethod
    def from_config(cls, url: str, attribution: str) -> "MapTiles":
        if not url:
            return cls()
        parts = urlsplit(url)
        fields = [(name, spec, conversion) for _, name, spec, conversion in Formatter().parse(url) if name is not None]
        relative = url.startswith("/") and not parts.netloc
        if (
            set(fields) != {("x", "", None), ("y", "", None), ("z", "", None)}
            or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or "\\" in url
            or any(char.isspace() for char in url)
            or not (relative or (parts.scheme == "https" and fullmatch(r"[A-Za-z0-9.:\[\]-]+", parts.netloc)))
        ):
            raise ValueError("Set MAP_TILE_URL to a same-origin or HTTPS {z}/{x}/{y} tile template.")
        if parts.hostname == "tile.openstreetmap.org":
            attribution = "OpenStreetMap contributors"
        if not attribution.strip():
            raise ValueError("Set MAP_TILE_ATTRIBUTION for the configured tile provider.")
        return cls(url, attribution.strip(), "" if relative else f"https://{parts.netloc}")


PIN_CONDITIONS = (Report.latitude.between(-90, 90), Report.longitude.between(-180, 180))


# Select coordinates from already authorized report conditions.
def map_pins(session, conditions, *, limit: int = MAP_LIMIT) -> tuple[list[dict], bool]:
    rows = session.execute(
        select(Report.id, Report.latitude, Report.longitude, Report.category)
        .where(*conditions, *PIN_CONDITIONS)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .limit(limit + 1)
    ).all()
    return [
        {"id": row.id, "lat": row.latitude, "lon": row.longitude, "category": row.category}
        for row in rows[:limit]
    ], len(rows) > limit


# Aggregate reports into geographic cells for hotspot shading.
def geographic_counts(session, conditions, *, limit: int = MAP_LIMIT):
    lat_bin = func.floor(Report.latitude * MAP_GRID_SCALE)
    lon_bin = func.floor(Report.longitude * MAP_GRID_SCALE)
    rows = session.execute(
        select(lat_bin.label("lat"), lon_bin.label("lon"), func.count().label("reports"))
        .where(*conditions, *PIN_CONDITIONS)
        .group_by(lat_bin, lon_bin)
        .order_by(func.count().desc(), lat_bin, lon_bin)
        .limit(limit)
    ).all()
    return [
        {"south": row.lat / MAP_GRID_SCALE, "west": row.lon / MAP_GRID_SCALE, "reports": row.reports}
        for row in rows
    ]


# Build the JSON data consumed by the bundled Leaflet map.
def map_payload(pins: list[dict], hotspots: list[dict], tiles: MapTiles, *, citizen: bool = False):
    return {
        "pins": pins, "hotspots": hotspots, "cell_size": 1 / MAP_GRID_SCALE,
        "tiles": {"url": tiles.url, "attribution": tiles.attribution, "origin": tiles.origin},
        "report_path": "/citizen/reports/" if citizen else "/staff/reports/",
    }
