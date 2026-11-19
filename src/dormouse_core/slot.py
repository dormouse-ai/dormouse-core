"""Occupancy: at most one active component per slot, and swapping that reverts.

The invariant this file exists for: after `deactivate`, the context is what it
was before `activate`, bit for bit.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .component import Component, ComponentError
from .effect import Effect


@dataclass
class Slot:
    """Holds active components and the effects that must be undone to remove them."""

    ctx: dict[str, str] = field(default_factory=dict)
    active: dict[str, Component] = field(default_factory=dict)  # by slot
    effects: dict[str, list[Effect]] = field(default_factory=dict)

    def occupant(self, slot: str) -> Component | None:
        """Return the component in `slot`, or None when it is empty."""
        return self.active.get(slot)

    def activate(self, comp: Component) -> None:
        """Activate a component, or refuse with a named reason before it mutates."""
        if comp.slot in self.active:
            raise ComponentError(
                f"slot {comp.slot!r} already holds {self.active[comp.slot].name!r}",
                f"deactivate it first, or use swap({comp.name!r})",
            )
        cf = comp.coeffects()
        gap = cf.unsatisfied(self.ctx)
        if gap:
            raise ComponentError(
                f"{comp.name!r} cannot activate: it {gap}",
                "change the context or pick a component whose coeffects match",
            )
        claimed = {
            name: other.name
            for other in self.active.values()
            for name in other.coeffects().exclusive
        }
        clash = next((name for name in cf.exclusive if name in claimed), None)
        if clash:
            raise ComponentError(
                f"{comp.name!r} and {claimed[clash]!r} both claim exclusive {clash!r}",
                "deactivate one of them, or drop the overlapping exclusive claim",
            )
        before = dict(self.ctx)
        try:
            produced = comp.activate(self.ctx)
        except Exception:
            # A failed activate never returns its effects, so the only complete
            # undo is the pre-activation snapshot. Restore in place: callers hold
            # a reference to ctx and must see it bit for bit as it was.
            self.ctx.clear()
            self.ctx.update(before)
            raise
        self.active[comp.slot] = comp
        self.effects[comp.slot] = list(produced)

    def deactivate(self, slot: str) -> None:
        """Revert the slot's effects in reverse order, then release the component."""
        comp = self.active.get(slot)
        if comp is None:
            raise ComponentError(f"slot {slot!r} is empty", "nothing to deactivate")
        for effect in reversed(self.effects[slot]):
            effect.revert()
        comp.deactivate()
        del self.active[slot]
        del self.effects[slot]

    def swap(self, comp: Component) -> None:
        """Replace whatever occupies the same slot, reverting it first."""
        if comp.slot in self.active:
            self.deactivate(comp.slot)
        self.activate(comp)
