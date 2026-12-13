"""Refresh src/assets/datasets/almaty_osm.json from OpenStreetMap.

Run manually when the snapshot should be updated:
    python scripts/update_osm_snapshot.py
Public Overpass servers are often overloaded; the script retries each category
across mirrors and keeps the previous data for any category that still fails.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from src.osm import ALL_TAGS, ALMATY_BBOX, SNAPSHOT_PATH, _overpass  # noqa: E402


def main(rounds=6):
    try:
        snap = json.load(open(SNAPSHOT_PATH, encoding="utf-8"))
    except (OSError, ValueError):
        snap = {"data": {}}
    s, w, n, e = ALMATY_BBOX
    pending = list(ALL_TAGS)
    for r in range(rounds):
        failed = []
        for tag in pending:
            data = _overpass(f"[out:json][timeout:120];nwr[{tag}]({s},{w},{n},{e});out skel center qt;", 120)
            if data is None:
                failed.append(tag)
                continue
            items = []
            for el in data.get("elements", []):
                c = el.get("center", el)
                if "lat" in c and "lon" in c:
                    items.append([f"{el['type'][0]}{el['id']}", round(c["lat"], 5), round(c["lon"], 5)])
            snap["data"][tag] = items
            print(f"{tag}: {len(items)}")
        pending = failed
        if not pending:
            break
        time.sleep(30 * (r + 1))
    snap.update(updated_at=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
                source="OpenStreetMap via Overpass API (ODbL)", bbox=list(ALMATY_BBOX))
    json.dump(snap, open(SNAPSHOT_PATH, "w", encoding="utf-8"), separators=(",", ":"), ensure_ascii=False)
    print("not updated:", pending or "none")


if __name__ == "__main__":
    main()
