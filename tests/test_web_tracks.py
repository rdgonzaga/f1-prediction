import re

from f1pred.web import tracks

LOCATIONS_2026 = [
    "melbourne", "shanghai", "suzuka", "miami", "montreal", "monaco", "barcelona", "spielberg",
    "silverstone", "spa-francorchamps", "budapest", "zandvoort", "monza", "madrid", "baku",
    "marina bay", "austin", "mexico city", "sao paulo", "las vegas", "lusail", "yas marina",
]


def _viewbox(svg: str) -> list[float]:
    return [float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split()]


def test_rotation_turns_the_outline():
    flat = tracks.outline_svg([0, 100, 100, 0], [0, 0, 10, 10], 0, "Test")
    turned = tracks.outline_svg([0, 100, 100, 0], [0, 0, 10, 10], 90, "Test")
    assert _viewbox(flat)[2] > _viewbox(flat)[3] and _viewbox(turned)[2] < _viewbox(turned)[3]


def test_outline_is_a_plain_line():
    svg = tracks.outline_svg([0, 50, 100], [0, 80, 0], 0, "Yas Marina")
    assert 'role="img"' in svg and 'aria-label="Yas Marina"' in svg
    assert "filter" not in svg and "blur" not in svg and "<circle" not in svg


def test_missing_circuit_gives_no_svg():
    assert tracks.track_svg("nowhere") == ""


def test_every_2026_location_has_an_outline():
    for loc in LOCATIONS_2026:
        assert tracks.track_svg(loc).startswith("<svg"), loc


def test_raw_schedule_locations_find_their_outline():
    for raw in ("Montréal", "Monte Carlo", "São Paulo", "Miami Gardens"):
        assert tracks.track_svg(raw).startswith("<svg"), raw


def test_fallback_outlines_use_f1_orientation():
    import json
    for key, rotation in ((153, 268.8), (12, 354.9)):
        assert json.loads((tracks.TRACK_DIR / f"{key}.json").read_text())["rotation"] == rotation
