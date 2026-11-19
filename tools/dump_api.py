"""Print the public surface, one callable per line, for the api-frozen CI gate.

Deterministic on purpose: the gate compares this output with `api.txt`, so a
public rename, a removed symbol, or a changed signature is a red build rather
than a silent break for anyone importing the package.
"""

from __future__ import annotations

import inspect
import pkgutil
import re

import dormouse_core

_ADDRESS = re.compile(r"0x[0-9a-fA-F]+")


def public_surface() -> list[str]:
    """Return one stable `module.name(signature)` line per public callable."""
    lines: list[str] = []
    for info in sorted(pkgutil.iter_modules(dormouse_core.__path__), key=lambda x: x.name):
        module = __import__(f"dormouse_core.{info.name}", fromlist=["*"])
        for name, obj in sorted(vars(module).items()):
            if name.startswith("_") or inspect.getmodule(obj) is not module or not callable(obj):
                continue
            sig = _ADDRESS.sub("0xADDR", str(inspect.signature(obj)))
            lines.append(f"{info.name}.{name}{sig}")
    return lines


def main() -> None:
    """Print every public callable this package exports, sorted."""
    for line in public_surface():
        print(line)


if __name__ == "__main__":
    main()
