"""Free address lookup for bus-route maps when no Google Maps key is set.

Uses OpenStreetMap's Nominatim service (no key, no card). Its usage policy asks for
at most one request a second, a real User-Agent, and caching: every answer (found or
not) is cached, so each stop is looked up once and later map views cost nothing.
"""
import hashlib
import logging
import time

import requests
from django.core.cache import cache

log = logging.getLogger(__name__)

URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "TOKLAK-Portals/1.0 (school management; route maps)"}
FOUND_FOR = 60 * 60 * 24 * 90   # 90 days
MISSING_FOR = 60 * 60 * 24      # try a place that wasn't found again tomorrow
MAX_NEW_LOOKUPS = 12            # per page view; the rest fill in on the next view


def _key(place):
    return "geo:osm:" + hashlib.sha256(place.strip().lower().encode()).hexdigest()


def lookup(place, country="ng"):
    """(lat, lng) for a place name, or None. Cached; makes at most one web request."""
    key = _key(place)
    hit = cache.get(key)
    if hit is not None:
        return tuple(hit) if hit else None
    try:
        r = requests.get(URL, headers=HEADERS, timeout=6,
                         params={"q": place, "format": "json", "limit": 1,
                                 **({"countrycodes": country} if country else {})})
        r.raise_for_status()
        rows = r.json()
    except Exception:  # network trouble: don't cache, try again next time
        log.warning("OpenStreetMap lookup failed for %r", place, exc_info=True)
        return None
    point = (float(rows[0]["lat"]), float(rows[0]["lon"])) if rows else None
    cache.set(key, list(point) if point else [], FOUND_FOR if point else MISSING_FOR)
    return point


def lookup_many(places, country="ng"):
    """Points for each place, in order (None where not found). Respects the 1-per-second rule."""
    out, made = [], 0
    for place in places:
        hit = cache.get(_key(place))
        if hit is not None:
            out.append(tuple(hit) if hit else None)
            continue
        if made >= MAX_NEW_LOOKUPS:
            out.append(None)
            continue
        if made:
            time.sleep(1)
        out.append(lookup(place, country))
        made += 1
    return out
