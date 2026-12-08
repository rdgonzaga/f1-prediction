"""Circuit outlines, from committed MultiViewer data, as inline SVG."""
from __future__ import annotations

import json
import math
from html import escape
from pathlib import Path

from f1pred.build import normalize_location

TRACK_DIR = Path(__file__).parent / "static" / "tracks"

CIRCUITS = {
    "melbourne": 10, "shanghai": 49, "suzuka": 46, "miami": 151, "montreal": 23, "monaco": 22,
    "barcelona": 15, "spielberg": 19, "silverstone": 2, "budapest": 4, "spa-francorchamps": 7,
    "zandvoort": 55, "monza": 39, "baku": 144, "marina bay": 61, "austin": 9, "mexico city": 65,
    "sao paulo": 14, "las vegas": 152, "lusail": 150, "yas marina": 70, "yas island": 70, "madrid": 153,
    "kuala lumpur": 12, "sepang": 12,
}


def outline_svg(x: list[float], y: list[float], rotation: float, label: str) -> str:
    a = math.radians(rotation)
    pts = [(px * math.cos(a) - py * math.sin(a), -(px * math.sin(a) + py * math.cos(a)))
           for px, py in zip(x, y)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    k = 400 / max(w, h)
    path = " L".join(f"{(px - min(xs)) * k + 8:.1f},{(py - min(ys)) * k + 8:.1f}" for px, py in pts[::2])
    return (f'<svg class="track" viewBox="0 0 {w * k + 16:.0f} {h * k + 16:.0f}" role="img" '
            f'aria-label="{escape(label)}"><path d="M{path} Z"/></svg>')


def track_svg(location: str) -> str:
    key = CIRCUITS.get(normalize_location(location))
    path = TRACK_DIR / f"{key}.json"
    if key is None or not path.exists():
        return ""
    d = json.loads(path.read_text(encoding="utf-8"))
    return outline_svg(d["x"], d["y"], d["rotation"], f"{d['name']} circuit")
