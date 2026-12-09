"""Count nearby objects via OpenStreetMap Overpass API (no API key needed).
Replaces the 2GIS Catalog API used in the 2024 version."""
import time
from functools import lru_cache

import requests

# Public Overpass servers are often overloaded, so we try several mirrors in turn.
OVERPASS_MIRRORS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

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


def resolve_category(query: str):
    q = (query or "").lower().strip()
    for key, tags in CATEGORIES.items():
        if key in q or q in key and q:
            return tags
    return None


def count_objects(lat: float, lon: float, radius: int, query: str, timeout: int = 25):
    """Return number of OSM objects of the given category within radius (m),
    or None if the category is unknown or every Overpass mirror failed.
    Results are cached by rounded coordinates (about 10 m)."""
    tags = resolve_category(query)
    if not tags:
        return None
    return _count_cached(round(float(lat), 4), round(float(lon), 4), int(radius), tuple(tags), timeout)


@lru_cache(maxsize=2048)
def _count_cached(lat, lon, radius, tags, timeout):
    parts = "".join(f"nwr[{t}](around:{radius},{lat},{lon});" for t in tags)
    ql = f"[out:json][timeout:{timeout}];({parts});out count;"
    for url in OVERPASS_MIRRORS:
        t0 = time.time()
        try:
            r = requests.post(url, data={"data": ql}, timeout=timeout + 5,
                              headers={"User-Agent": "AirWay/2.0 (student project)"})
            if r.status_code != 200:
                print(f"Overpass {url}: HTTP {r.status_code}")
                continue
            data = r.json()  # error pages come back as HTML -> ValueError
            elements = data.get("elements", [])
            total = int(elements[0].get("tags", {}).get("total", 0)) if elements else 0
            print(f"Overpass {url}: {total} in {time.time() - t0:.1f}s")
            return total
        except (requests.RequestException, ValueError, KeyError, IndexError) as e:
            print(f"Overpass {url}: {e}")
    raise _AllMirrorsFailed()


class _AllMirrorsFailed(Exception):
    pass


_raw = count_objects


def count_objects(lat, lon, radius, query, timeout: int = 25):  # noqa: F811
    try:
        return _raw(lat, lon, radius, query, timeout)
    except _AllMirrorsFailed:
        return None  # not cached, so the next request retries
