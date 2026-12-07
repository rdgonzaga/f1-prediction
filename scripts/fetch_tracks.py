"""One-off: fetch circuit outlines into src/f1pred/web/static/tracks/. Not part of the build."""
import json
import math
import sys
import urllib.request

from f1pred.web.tracks import CIRCUITS, TRACK_DIR

YEAR = 2026
# Rotations fitted by eye-checked overlay on F1's 2026 track maps.
GEOJSON = {153: ("es-2026", "Madring", 268.8), 12: ("my-1999", "Sepang", 354.9)}


def fetch(key: int, year: int = YEAR) -> dict:
    req = urllib.request.Request(f"https://api.multiviewer.app/api/v1/circuits/{key}/{year}",
                                 headers={"User-Agent": "parc-ferme-site"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        d = json.load(resp)
    return {"x": d["x"], "y": d["y"], "rotation": d["rotation"], "name": d["circuitName"]}


def fetch_geojson(key: int) -> dict:
    """bacinger/f1-circuits (MIT) for circuits MultiViewer lacks."""
    slug, name, rotation = GEOJSON[key]
    url = f"https://raw.githubusercontent.com/bacinger/f1-circuits/master/circuits/{slug}.geojson"
    with urllib.request.urlopen(url, timeout=60) as resp:
        coords = json.load(resp)["features"][0]["geometry"]["coordinates"]
    lat0 = math.radians(sum(c[1] for c in coords) / len(coords))
    return {"x": [c[0] * math.cos(lat0) for c in coords], "y": [c[1] for c in coords],
            "rotation": rotation, "name": name}


def main(keys: list[int]) -> None:
    TRACK_DIR.mkdir(parents=True, exist_ok=True)
    for key in keys or sorted(set(CIRCUITS.values()) | set(GEOJSON)):
        d = fetch_geojson(key) if key in GEOJSON else fetch(key)
        (TRACK_DIR / f"{key}.json").write_text(json.dumps(d), encoding="utf-8", newline="\n")
        print(key, d["name"], flush=True)


if __name__ == "__main__":
    main([int(k) for k in sys.argv[1:]])
