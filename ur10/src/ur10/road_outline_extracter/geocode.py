"""Reverse geocoding: a street address for a lat/lon point.

OSM gives us the road *geometry*; to name where a road run actually is we ask
OpenStreetMap's **Nominatim** reverse geocoder for the address at a coordinate.
Like elevation.py this queries a free, key-less public API
(``nominatim.openstreetmap.org``) over stdlib ``urllib`` -- no extra dependency --
and is best-effort: the Roads tab catches any failure so a flaky or rate-limited
geocoder never blocks an extraction.

Nominatim's usage policy asks for an identifying ``User-Agent`` and at most one
request per second; we send the header and only ever geocode a single point per
click, so we stay well inside it.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

from .models import LatLon

# Public Nominatim endpoint. jsonv2 gives a flat ``display_name`` (full address)
# plus a structured ``address`` breakdown.
_API_URL = "https://nominatim.openstreetmap.org/reverse"

# Nominatim's usage policy requires a User-Agent that identifies the application.
_USER_AGENT = "plottur10-roads/1.0 (UR10 road plotter)"

# zoom 18 ~= building/street level: enough to resolve the road, not so fine we
# get a house number that misrepresents the run.
_ZOOM = 18


def reverse_geocode(point: LatLon, timeout: float = 15.0) -> str:
    """Full display address at ``point`` via Nominatim reverse geocoding.

    Returns Nominatim's ``display_name`` -- a human-readable address string like
    "Mount Hamilton Road, Santa Clara County, California, United States". Raises
    on any network/API error or if the point has no address (the caller decides
    whether that is fatal).
    """
    query = urllib.parse.urlencode({
        "format": "jsonv2",
        "lat": f"{point.lat:.6f}",
        "lon": f"{point.lon:.6f}",
        "zoom": _ZOOM,
        "addressdetails": 1,
    })
    req = urllib.request.Request(
        f"{_API_URL}?{query}", headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode())
    if "error" in data:
        raise RuntimeError(f"geocoder: {data['error']}")
    name = data.get("display_name")
    if not name:
        raise RuntimeError("geocoder returned no address for this point")
    return name
