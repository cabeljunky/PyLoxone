"""Every import of the integration's own modules resolves, also the lazy ones inside functions.

Factories and entities import platform modules lazily (the platform modules
import the controls package at their top). A lazy import is only run when
its function is, so a wrong path there is not found by importing the module.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "custom_components" / "loxone"


def _module_name(path: Path) -> list[str]:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    return parts[:-1] if parts[-1] == "__init__" else parts


def _resolve(path: Path, node: ast.ImportFrom) -> str:
    if not node.level:
        return node.module or ""
    package = _module_name(path) if path.name == "__init__.py" else _module_name(path)[:-1]
    base = package[: len(package) - (node.level - 1)]
    return ".".join(base + ([node.module] if node.module else []))


def _module_file(module: str) -> Path | None:
    path = ROOT.joinpath(*module.split("."))
    if (path / "__init__.py").exists():
        return path / "__init__.py"
    return path.with_suffix(".py") if path.with_suffix(".py").exists() else None


def _defined_names(path: Path) -> set[str] | None:
    """Top-level names of a module; None when it replaces itself in sys.modules."""
    source = path.read_text()
    if "sys.modules[__name__]" in source:
        return None
    tree = ast.parse(source)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.TypeAlias):
            names.add(node.name.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {(alias.asname or alias.name).split(".")[0] for alias in node.names}
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.If, ast.Try)):
            names |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
            names |= {(a.asname or a.name).split(".")[0] for n in ast.walk(node)
                      if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    return names


def _broken_imports() -> list[str]:
    broken = []
    for path in sorted([*PACKAGE.rglob("*.py"), *(ROOT / "tests").rglob("*.py")]):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.ImportFrom):
                continue
            module = _resolve(path, node)
            if not module.startswith("custom_components.loxone"):
                continue
            where = f"{path.relative_to(ROOT)}:{node.lineno}"
            module_file = _module_file(module)
            if module_file is None:
                broken.append(f"{where}: no module {module}")
                continue
            names = _defined_names(module_file)
            if names is None:
                continue
            broken += [f"{where}: {module} has no {alias.name}" for alias in node.names
                       if alias.name not in names and _module_file(f"{module}.{alias.name}") is None]
    return broken


def test_every_import_of_the_integration_resolves():
    assert _broken_imports() == []
