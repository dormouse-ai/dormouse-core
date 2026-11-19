"""The api-frozen gate catches signature edits but ignores private churn."""

from __future__ import annotations

import inspect
from pathlib import Path

from dormouse_core import config, order
from tools.dump_api import public_surface

API_TXT = Path(__file__).resolve().parents[1] / "api.txt"


def test_api_txt_matches_generated_surface() -> None:
    """The checked-in surface is the one the CI diff compares against."""
    assert API_TXT.read_text(encoding="utf-8").splitlines() == public_surface()


def test_signature_change_is_caught() -> None:
    """Adding a parameter to a public callable changes the frozen surface."""
    baseline = public_surface()
    fn = order.topo_order
    original = inspect.signature(fn)
    added = inspect.Parameter("strict", inspect.Parameter.KEYWORD_ONLY, default=True)
    fn.__signature__ = original.replace(  # type: ignore[attr-defined]
        parameters=[*original.parameters.values(), added]
    )
    try:
        assert public_surface() != baseline
    finally:
        del fn.__signature__  # type: ignore[attr-defined]


def test_private_rename_is_not_caught() -> None:
    """Renaming a private function leaves the frozen surface untouched."""
    baseline = public_surface()
    config._renamed = config._coerce  # type: ignore[attr-defined]
    del config._coerce  # type: ignore[attr-defined]
    try:
        assert public_surface() == baseline
    finally:
        config._coerce = config._renamed  # type: ignore[attr-defined]
        del config._renamed  # type: ignore[attr-defined]
