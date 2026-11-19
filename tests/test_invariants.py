"""The three holes the discipline layer must close: claims, rollback, annotations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

import pytest

from dormouse_core import config
from dormouse_core.coeffects import Coeffects
from dormouse_core.component import ComponentError
from dormouse_core.effect import Effect
from dormouse_core.errors import LoudError
from dormouse_core.slot import Slot


class Claimer:
    """Claims a set of exclusive names, without touching the context."""

    def __init__(self, name: str, slot: str, exclusive: tuple[str, ...] = ()) -> None:
        self.name = name
        self.slot = slot
        self.exclusive = exclusive
        self.activated = False

    def coeffects(self) -> Coeffects:
        return Coeffects(exclusive=self.exclusive)

    def activate(self, ctx: dict[str, str]) -> list[Effect]:
        self.activated = True
        return []

    def deactivate(self) -> None:
        self.activated = False


class Leaker:
    """Mutates the context, then raises before returning any effects."""

    name = "leaker"
    slot = "attn"

    def __init__(self, keys: list[str]) -> None:
        self.keys = keys

    def coeffects(self) -> Coeffects:
        return Coeffects()

    def activate(self, ctx: dict[str, str]) -> list[Effect]:
        for key in self.keys:
            Effect.set(ctx, key, "leak")
        raise RuntimeError("boom")

    def deactivate(self) -> None:
        return None


def test_exclusive_claim_conflict_is_a_named_refusal() -> None:
    ctx: dict[str, str] = {}
    slot = Slot(ctx=ctx)
    first = Claimer("first", "attn", ("cache",))
    slot.activate(first)
    second = Claimer("second", "ffn", ("cache",))
    with pytest.raises(ComponentError) as e:
        slot.activate(second)
    assert "cache" in str(e.value)
    assert "first" in str(e.value)
    assert "Escape" in str(e.value)
    assert second.activated is False, "refusal must precede mutation"
    assert slot.occupant("attn") is first
    assert slot.occupant("ffn") is None
    assert ctx == {}


def test_non_overlapping_exclusive_claims_coexist() -> None:
    slot = Slot()
    slot.activate(Claimer("a", "attn", ("x",)))
    slot.activate(Claimer("b", "ffn", ("y",)))
    assert slot.occupant("attn") is not None
    assert slot.occupant("ffn") is not None


def test_failed_activate_restores_context_bit_for_bit() -> None:
    ctx = {"keep": "me", "a": "old"}
    before = dict(ctx)
    slot = Slot(ctx=ctx)
    with pytest.raises(RuntimeError, match="boom"):
        slot.activate(Leaker(["a", "new"]))
    assert ctx == before
    assert ctx is slot.ctx, "restore in place: the caller's reference must see it"
    assert slot.active == {}
    assert slot.effects == {}


@dataclass
class Typed(config.Config):
    """A config whose fields need more than the four scalar checks."""

    mode: Literal["a", "b"] = "a"
    limit: Optional[int] = None  # noqa: UP045 - exercises the typing.Union branch
    ratio: float | None = None  # PEP 604 union exercises the types.UnionType branch
    tags: list[str] = field(default_factory=list)


def test_literal_refuses_a_value_outside_the_set() -> None:
    with pytest.raises(LoudError) as e:
        Typed.from_mapping({"mode": 12345})
    assert "mode" in str(e.value)
    assert "one of" in str(e.value)


def test_literal_accepts_a_member() -> None:
    assert Typed.from_mapping({"mode": "b"}).mode == "b"


def test_optional_refuses_the_wrong_inner_type() -> None:
    with pytest.raises(LoudError):
        Typed.from_mapping({"limit": "fast"})
    with pytest.raises(LoudError):
        Typed.from_mapping({"ratio": True})


def test_optional_accepts_none_and_a_rightly_typed_value() -> None:
    assert Typed.from_mapping({"limit": None}).limit is None
    assert Typed.from_mapping({"limit": 7}).limit == 7
    assert Typed.from_mapping({"ratio": 0.5}).ratio == 0.5


def test_container_type_is_checked() -> None:
    with pytest.raises(LoudError):
        Typed.from_mapping({"tags": "a,b"})
    assert Typed.from_mapping({"tags": ["a"]}).tags == ["a"]
