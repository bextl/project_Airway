"""Count nearby objects via OpenStreetMap (no API key needed).
Replaces the 2GIS Catalog API used in the 2024 version.

Public Overpass servers are often overloaded, so for Almaty (the only city with
air-quality data) the server downloads all needed objects once in the background
and counts them locally. Other cities fall back to a live Overpass query.
"""
import json
import math
import os
import threading
import time
from functools import lru_cache

import requests

OVERPASS_MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
HEADERS = {"User-Agent": "AirWay/2.0 (student project; github.com/bextl/project_Airway)"}

# Russian query -> list of OSM tag filters
CATEGORIES = {
    "парк": ['leisure=park'],
    "зарядка": ['amenity=charging_station'],
    "магазин": ['shop=supermarket', 'shop=convenience', 'shop=mall'],
    "школа": ['amenity=school'],
    "детский сад": ['amenity=kindergarten'],
    "аптека": ['amenity=pharmacy'],
    "больница": ['amenity=hospital', 'amenity=clinic'],
    "поликлиника": ['amenity=clinic', 'amenity=doctors'],
    "остановка": ['highway=bus_stop'],
    "кафе": ['amenity=cafe', 'amenity=restaurant', 'amenity=fast_food'],
    "спортзал": ['leisure=fitness_centre', 'leisure=sports_centre'],
    "банкомат": ['amenity=atm'],
}
ALL_TAGS = sorted({t for tags in CATEGORIES.values() for t in tags})

# south, west, north, east
ALMATY_BBOX = (43.05, 76.65, 43.45, 77.20)


def resolve_category(query: str):
    q = (query or "").lower().strip()
    for key, tags in CATEGORIES.items():
        if key in q or q in key and q:
            return tags
    return None


def _in_almaty(lat, lon):
    s, w, n, e = ALMATY_BBOX
    return s <= lat <= n and w <= lon <= e


def _haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _overpass(ql, timeout):
    """Run a query against the mirrors in turn; return parsed JSON or None."""
    for url in OVERPASS_MIRRORS:
        t0 = time.time()
        try:
            r = requests.post(url, data={"data": ql}, timeout=timeout + 10, headers=HEADERS)
            if r.status_code != 200:
                print(f"Overpass {url}: HTTP {r.status_code}")
                continue
            data = r.json()  # error pages come back as HTML -> ValueError
            print(f"Overpass {url}: ok in {time.time() - t0:.1f}s")
            return data
        except (requests.RequestException, ValueError) as e:
            print(f"Overpass {url}: {e}")
    return None


# ---------- Almaty: local copy of OSM objects ----------

_ALMATY = {}           # tag -> {(type, id): (lat, lon)}
_ALMATY_STATUS = {"loaded_tags": 0, "total_tags": len(ALL_TAGS), "objects": 0, "updated_at": None, "source": None}
_LOCK = threading.Lock()


def _load_tag(tag):
    s, w, n, e = ALMATY_BBOX
    ql = f"[out:json][timeout:90];nwr[{tag}]({s},{w},{n},{e});out skel center qt;"
    data = _overpass(ql, 60)
    if data is None:
        return False
    pts = {}
    for el in data.get("elements", []):
        if "lat" in el and "lon" in el:
            pts[(el["type"], el["id"])] = (el["lat"], el["lon"])
        elif "center" in el:
            pts[(el["type"], el["id"])] = (el["center"]["lat"], el["center"]["lon"])
    with _LOCK:
        _ALMATY[tag] = pts
        _ALMATY_STATUS["loaded_tags"] = len(_ALMATY)
        _ALMATY_STATUS["objects"] = sum(len(v) for v in _ALMATY.values())
        _ALMATY_STATUS["updated_at"] = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        _ALMATY_STATUS["source"] = "live"
    return True


SNAPSHOT_PATH = os.path.join(os.path.dirname(__file__), "assets", "datasets", "almaty_osm.json")


def _load_snapshot():
    """Load the OSM snapshot bundled with the repo, so counts work right after
    a restart even when every Overpass mirror is down."""
    try:
        with open(SNAPSHOT_PATH, encoding="utf-8") as f:
            snap = json.load(f)
    except (OSError, ValueError) as e:
        print(f"OSM snapshot not loaded: {e}")
        return
    with _LOCK:
        for tag, items in snap.get("data", {}).items():
            _ALMATY[tag] = {key: (lat, lon) for key, lat, lon in items}
        _ALMATY_STATUS["loaded_tags"] = len(_ALMATY)
        _ALMATY_STATUS["objects"] = sum(len(v) for v in _ALMATY.values())
        _ALMATY_STATUS["updated_at"] = snap.get("updated_at", "snapshot")
        _ALMATY_STATUS["source"] = "snapshot"
    print(f"OSM snapshot loaded: {_ALMATY_STATUS['objects']} objects")


def _loader():
    time.sleep(24 * 3600 if _ALMATY_STATUS.get("source") == "snapshot" else 0)
    while True:
        pending = list(ALL_TAGS)
        delay = 30
        while pending:
            pending = [t for t in pending if not _load_tag(t)]
            if pending:
                time.sleep(delay)
                delay = min(delay * 2, 900)
        time.sleep(24 * 3600)  # refresh once a day


def start_almaty_preload():
    _load_snapshot()
    threading.Thread(target=_loader, daemon=True, name="osm-almaty-preload").start()


def almaty_status():
    with _LOCK:
        return dict(_ALMATY_STATUS)


def _count_local(lat, lon, radius, tags):
    with _LOCK:
        if not all(t in _ALMATY for t in tags):
            return None
        seen = {}
        for t in tags:
            seen.update(_ALMATY[t])
    return sum(1 for (plat, plon) in seen.values() if _haversine_m(lat, lon, plat, plon) <= radius)


# ---------- public API ----------

def count_objects(lat: float, lon: float, radius: int, query: str, timeout: int = 25):
    """Return number of OSM objects of the given category within radius (m),
    or None if the category is unknown or the map data is unavailable."""
    tags = resolve_category(query)
    if not tags:
        return None
    lat, lon, radius = float(lat), float(lon), int(radius)
    if _in_almaty(lat, lon):
        local = _count_local(lat, lon, radius, tags)
        if local is not None:
            return local
    try:
        return _count_live(round(lat, 4), round(lon, 4), radius, tuple(tags), timeout)
    except _AllMirrorsFailed:
        return None  # not cached, so the next request retries


class _AllMirrorsFailed(Exception):
    pass


@lru_cache(maxsize=2048)
def _count_live(lat, lon, radius, tags, timeout):
    parts = "".join(f"nwr[{t}](around:{radius},{lat},{lon});" for t in tags)
    data = _overpass(f"[out:json][timeout:{timeout}];({parts});out count;", timeout)
    if data is None:
        raise _AllMirrorsFailed()
    elements = data.get("elements", [])
    try:
        return int(elements[0].get("tags", {}).get("total", 0)) if elements else 0
    except (ValueError, IndexError, AttributeError):
        raise _AllMirrorsFailed()
