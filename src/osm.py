"""Count nearby objects via OpenStreetMap Overpass API (no API key needed).
Replaces the 2GIS Catalog API used in the 2024 version."""
import requests

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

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


def count_objects(lat: float, lon: float, radius: int, query: str, timeout: int = 20):
    """Return number of OSM objects of the given category within radius (m),
    or None if the category is unknown or Overpass is unavailable."""
    tags = resolve_category(query)
    if not tags:
        return None
    parts = "".join(f"nwr[{t}](around:{int(radius)},{float(lat)},{float(lon)});" for t in tags)
    ql = f"[out:json][timeout:{timeout}];({parts});out count;"
    try:
        r = requests.post(OVERPASS_URL, data={"data": ql}, timeout=timeout + 5,
                          headers={"User-Agent": "AirWay/2.0 (student project)"})
        r.raise_for_status()
        elements = r.json().get("elements", [])
        if not elements:
            return 0
        return int(elements[0].get("tags", {}).get("total", 0))
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"Overpass error: {e}")
        return None
