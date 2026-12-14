import json, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'pipeline'))
import layout

GOOD = {"colors": {"navy": {"--growth": "#32c759", "--band": "0.21"}}, "blocks": {"Depth gauge": False},
        "cards": [{"id": "regimeCard", "show": True, "wide": True}]}


def test_accepts_dashboard_layout():
    assert layout.check(json.dumps(GOOD)) == GOOD


@pytest.mark.parametrize('bad', [
    {"x": 1},
    {"colors": {"navy": {"--bg": "red;}</script>"}}},
    {"colors": {"other": {}}},
    {"blocks": {"Unknown block": False}},
    {"cards": [{"id": "evil", "show": True, "wide": True}]},
    {"cards": [{"id": "regimeCard", "show": "yes", "wide": True}]},
])
def test_rejects_anything_else(bad):
    with pytest.raises(ValueError):
        layout.check(json.dumps(bad))
