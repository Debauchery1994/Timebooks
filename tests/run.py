"""Run the tests: only the ones for what changed while working, or all of them before a commit.

  .venv\\Scripts\\python tests\\run.py           quick: the test files for the code changed since the last commit
  .venv\\Scripts\\python tests\\run.py --all     everything (before every commit and release)
  .venv\\Scripts\\python tests\\run.py sales     just tests/test_sales.py (any names, with or without "test_")

Quick runs every test file that imports a changed module or a module that uses it (directly or through others),
plus any test file that changed itself. A change to
code nearly everything leans on (models, calc, storage, paths) runs everything. Changed code no test imports (most
of ui/) is named, so it gets checked in the app. Quick is for while you work; the full run before a commit is still
the rule.
"""
from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
SHARED = {"models", "calc", "storage", "paths", "__init__"}   # nearly everything uses these: run it all


def changed_files() -> list[str]:
    """Files changed since the last commit (staged, unstaged and new)."""
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return [line[3:].split(" -> ")[-1].strip().strip('"') for line in out.splitlines() if line[3:].strip()]


def users() -> dict[str, set[str]]:
    """module name ("sales", "ui.pin") -> the test modules that import it."""
    found: dict[str, set[str]] = {}
    for t in TESTS.glob("test_*.py"):
        for node in ast.walk(ast.parse(t.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "timecard":
                inner = node.module.split(".", 1)[1] if "." in node.module else ""
                if inner in ("", "ui"):   # from timecard import sales / from timecard.ui import pin
                    mods = [f"{inner}.{a.name}" if inner else a.name for a in node.names]
                else:                     # from timecard.models import Sale
                    mods = [inner]
            elif isinstance(node, ast.Import):
                mods = [a.name.split(".", 1)[1] for a in node.names if a.name.startswith("timecard.")]
            else:
                continue
            for m in mods:
                found.setdefault(m, set()).add(t.stem)
    return found


def dependents() -> dict[str, set[str]]:
    """module -> the timecard modules that import it (directly)."""
    pkg = ROOT / "timecard"
    found: dict[str, set[str]] = {}
    for f in pkg.rglob("*.py"):
        me = ".".join(f.relative_to(pkg).with_suffix("").parts)
        base = me.split(".")[:-1]   # the package the module is in: [] or ["ui"]
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or not node.level:
                continue
            where = base[:len(base) - (node.level - 1)] if node.level > 1 else base
            if node.module:
                mods = [".".join(where + node.module.split("."))]
            else:
                mods = [".".join(where + [a.name]) for a in node.names]
            for m in mods:
                found.setdefault(m, set()).add(me)
    return found


def affected(mod: str, deps: dict[str, set[str]]) -> set[str]:
    """The module and everything that imports it, directly or through others."""
    seen, todo = {mod}, [mod]
    while todo:
        for d in deps.get(todo.pop(), ()):
            if d not in seen:
                seen.add(d)
                todo.append(d)
    return seen


def pick(files: list[str]) -> tuple[list[str] | None, list[str]]:
    """(the test modules for these changed files, or None = run everything; changed code no test imports)."""
    found: set[str] = set()
    untested: list[str] = []
    by_module = deps = None
    for f in files:
        p = Path(f)
        if p.suffix != ".py":
            continue
        if p.parts[0] == "tests":
            if p.name.startswith("test_"):
                found.add(p.stem)
            continue
        if p.parts[0] != "timecard":
            continue
        if p.stem in SHARED:
            return None, []
        if by_module is None:
            by_module, deps = users(), dependents()
        mod = ".".join(p.with_suffix("").parts[1:])   # "sales", "ui.sales_tab"
        tests = set().union(*(by_module.get(m, set()) for m in affected(mod, deps)))
        if tests:
            found |= tests
        else:
            untested.append(f)
    return sorted(found), untested


def main(argv: list[str]) -> int:
    sys.path[:0] = [str(ROOT), str(TESTS)]
    if "--all" in argv:
        names = None
    elif argv:
        names = [a if a.startswith("test_") else f"test_{a}" for a in argv]
    else:
        names, untested = pick(changed_files())
        for f in untested:
            print(f"No test imports {f}: check that change in the app (or run --all).", flush=True)
        if names == []:
            print("No tests to run for what changed (use --all to run everything).")
            return 0
    loader = unittest.defaultTestLoader
    if names is None:
        print("Running every test.", flush=True)
        suite = loader.discover(str(TESTS), top_level_dir=str(TESTS))
    else:
        print("Running " + ", ".join(names) + ".", flush=True)
        suite = loader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
