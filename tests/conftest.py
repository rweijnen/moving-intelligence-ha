"""Load the integration modules without importing Home Assistant."""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "mi_home"
PKG = "mi_home_under_test"


def _load(name: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"{PKG}.{name}", COMPONENT_DIR / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


if PKG not in sys.modules:
    # Synthetic package so `from .const import ...` resolves, while skipping
    # mi_home/__init__.py (which needs Home Assistant installed).
    pkg = types.ModuleType(PKG)
    pkg.__path__ = [str(COMPONENT_DIR)]
    sys.modules[PKG] = pkg
    _load("const")
    _load("stomp")

stomp = sys.modules[f"{PKG}.stomp"]
