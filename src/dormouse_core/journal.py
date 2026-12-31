"""The run journal: one append-only record per run, readable by a human and a tool.

Why a journal and not log files: three times a run reported a number that could
not be reconstructed afterwards, because the config lived in a shell history, the
seed lived in a script, and the loss lived in a `grep` over stdout. A journal
makes the run itself the artifact — every number, every config change, every
segment boundary is one JSON object per line, and `status` reads only this.

Append-only matters for a second reason: a hot swap (a component replaced, a
kernel upgraded) must appear as an event *with a step number*, not as a silent
change between two log files. That is what keeps a swapped run reproducible.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from .errors import LoudError

#: The events a run may write. A closed set, because an event nobody reads is a
#: field nobody validates.
KINDS = frozenset(
    {
        "start",
        "step",
        "eval",
        "swap",
        "end",
        "alpha_clamped",
        "lowbit",
        "stop",
        #: The base-forgetting gate: one baseline at step 0, one measurement per check.
        "gate",
        "gate_base",
        "lipschitz",
        #: The pre-flight block: what the run will do, recorded before the first step.
        "preflight",
        #: The code the run executes: git head, dirty blobs, tree hash, config hash.
        "code_identity",
        #: The first record of a journal segment written by a resume: it names the
        #: segment that continues before it. Never written by `Journal.write`.
        "resume",
    }
)


@dataclass
class Journal:
    """Append-only JSONL of a single run.

    The default write path opens, appends and closes per record, which is the
    behaviour every existing caller keeps. `begin()` switches the instance to
    a trainer-lifetime handle: one buffered file object, flushed every
    `flush_every` writes and on `flush()`/`close()`, so a per-step writer
    pays one syscall burst per flush instead of one open/write/close per
    record. Records buffered past the last flush are lost on a kill; the
    checkpoint cadence bounds that loss exactly as it bounds re-training.
    """

    path: Path
    records: list[dict[str, Any]] = field(default_factory=list)
    _fh: IO[str] | None = field(default=None, repr=False, compare=False)
    _flush_every: int = field(default=0, repr=False, compare=False)
    _since_flush: int = field(default=0, repr=False, compare=False)

    @classmethod
    def open(cls, path: str | Path) -> Journal:
        """Open (or create) a journal, loading whatever is already there."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        journal = cls(path=p)
        if p.exists():
            journal.records = _load(p)
        return journal

    def write(self, kind: str, **fields: Any) -> dict[str, Any]:
        """Append one event; `kind` must be one the project knows how to read."""
        if kind not in KINDS:
            raise LoudError(
                f"unknown journal event {kind!r}",
                f"use one of: {', '.join(sorted(KINDS))}",
            )
        if "step" in fields and not isinstance(fields["step"], int):
            raise LoudError("journal 'step' must be an int", "pass the optimizer step as an int")
        record = {"kind": kind, "t": round(time.time(), 3), **fields}
        line = json.dumps(record, sort_keys=True) + "\n"
        if self._fh is not None:
            self._fh.write(line)
            self._since_flush += 1
            if self._flush_every > 0 and self._since_flush >= self._flush_every:
                self.flush()
        else:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        self.records.append(record)
        return record

    def begin(self, *, flush_every: int = 50) -> Journal:
        """Open the lifetime handle; buffered writes flush every `flush_every` records.

        Idempotent while open. `flush_every=0` means flush only on
        `flush()`/`close()` (the Python buffer still drains at its own size).
        """
        if self._fh is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = self.path.open("a", encoding="utf-8")
            self._flush_every = flush_every
            self._since_flush = 0
        return self

    def flush(self) -> None:
        """Push buffered records to the OS. No fsync: checkpoints fsync their own file."""
        if self._fh is not None:
            self._fh.flush()
            self._since_flush = 0

    def close(self) -> None:
        """Flush and close the lifetime handle. Later writes use the per-record path."""
        if self._fh is not None:
            try:
                self._fh.flush()
            finally:
                self._fh.close()
                self._fh = None
            self._since_flush = 0

    def __enter__(self) -> Journal:
        """Begin the lifetime handle for a `with` block."""
        return self.begin()

    def __exit__(self, *exc: object) -> None:
        """Close (flush included) at the end of a `with` block."""
        self.close()

    def last(self, kind: str) -> dict[str, Any] | None:
        """Return the most recent event of a kind, or None."""
        for record in reversed(self.records):
            if record.get("kind") == kind:
                return dict(record)
        return None

    def segments(self) -> list[dict[str, Any]]:
        """Return the swap events: every point where the run changed shape."""
        return [r for r in self.records if r.get("kind") == "swap"]

    def summary(self) -> str:
        """One line a human can read: phase, step, last metric."""
        start = self.last("start") or {}
        step = self.last("step") or {}
        tail = self.last("end") or {}
        phase = "ended" if tail else ("running" if step else "not started")
        return (
            f"{phase} step={step.get('step', 0)} "
            f"config={start.get('config', '?')} segments={len(self.segments())}"
        )


def _load(path: Path) -> list[dict[str, Any]]:
    """Read a journal, tolerating a truncated last line and refusing any other damage.

    A process killed mid-write leaves half a JSON line at the end of the file; that line
    is a crash artifact, and refusing it means the run cannot resume from the checkpoint
    that is perfectly intact. Damage anywhere else is a real corruption and still
    raises.

    A resume appends `{"kind": "resume", "step": N}` to the live file instead of
    rewriting it (a concurrent append was lost when the file was replaced: 3191 of 4000
    records). Records at or after `N` that precede the marker belong to the interrupted
    attempt and the resumed run is about to write them again; they are dropped here.
    Nothing after the marker is dropped, and the file itself is never replaced.
    """
    out: list[dict[str, Any]] = []
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for index, line in enumerate(lines, start=1):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            if index == len(lines):
                break
            raise LoudError(
                f"{path}: line {index}: corrupted journal ({exc.msg})",
                "a journal is append-only; restore the line or start a new run",
            ) from None
        if not isinstance(record, dict):
            out.append(record)
            continue
        if record.get("kind") == "resume" and isinstance(record.get("step"), int):
            cutoff = record["step"]
            out = [
                item
                for item in out
                if not (
                    isinstance(item, dict)
                    and isinstance(item.get("step"), int)
                    and item["step"] >= cutoff
                )
            ]
            continue
        out.append(record)
    return out
