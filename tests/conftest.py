"""Load the integration modules without a Home Assistant install.

Home Assistant is a heavy dependency and is not needed to exercise the pure
logic in this integration (geometry simplification, journey merging, GeoJSON
rendering). This module installs minimal stubs for the `homeassistant.*`
imports and then loads the component's modules from source.

The one stub that is more than a placeholder is `SensorEntityDescription`,
which must be a real dataclass because `MiSensorDescription` extends it.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

COMPONENT_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "mi_home"
PKG = "mi_home_under_test"


class _AutoMeta(type):
    """Class whose unknown attributes resolve to themselves (enum members etc.)."""

    def __getattr__(cls, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        value = f"{cls.__name__}.{name}"
        setattr(cls, name, value)
        return value

    def __getitem__(cls, _item: Any) -> type:
        return cls  # supports Generic subscripting, e.g. CoordinatorEntity[X]


class _AutoModule(types.ModuleType):
    """Module whose unknown attributes resolve to placeholder classes."""

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        obj = _AutoMeta(name, (), {})
        setattr(self, name, obj)
        return obj


_HA_MODULES = (
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.sensor",
    "homeassistant.components.device_tracker",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.exceptions",
    "homeassistant.helpers",
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.entity_platform",
    "homeassistant.helpers.storage",
    "homeassistant.helpers.update_coordinator",
    "homeassistant.util",
    "homeassistant.util.dt",
)


@dataclass(frozen=True, kw_only=True)
class _SensorEntityDescription:
    """Stand-in for homeassistant.components.sensor.SensorEntityDescription."""

    key: str
    translation_key: str | None = None
    native_unit_of_measurement: str | None = None
    device_class: Any = None
    state_class: Any = None
    icon: str | None = None
    name: Any = None
    entity_category: Any = None


def _install_ha_stubs() -> None:
    for name in _HA_MODULES:
        if name in sys.modules:
            continue
        module = _AutoModule(name)
        sys.modules[name] = module
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, module)

    sys.modules["homeassistant.components.sensor"].SensorEntityDescription = (
        _SensorEntityDescription
    )

    dt_stub = sys.modules["homeassistant.util.dt"]
    # Tests set DEFAULT_TIME_ZONE to pin the timezone HA would be configured with.
    dt_stub.DEFAULT_TIME_ZONE = None

    def _as_local(value: datetime) -> datetime:
        tz = dt_stub.DEFAULT_TIME_ZONE
        return value.astimezone(tz) if tz is not None else value.astimezone()

    dt_stub.as_local = _as_local


def _load(name: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"{PKG}.{name}", COMPONENT_DIR / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


if PKG not in sys.modules:
    _install_ha_stubs()
    # Synthetic package so `from .const import ...` resolves, while skipping
    # mi_home/__init__.py (which pulls in the real Home Assistant).
    pkg = types.ModuleType(PKG)
    pkg.__path__ = [str(COMPONENT_DIR)]
    sys.modules[PKG] = pkg
    for _name in ("const", "stomp", "api", "coordinator", "device_tracker", "sensor"):
        _load(_name)

const = sys.modules[f"{PKG}.const"]
stomp = sys.modules[f"{PKG}.stomp"]
coordinator = sys.modules[f"{PKG}.coordinator"]
sensor = sys.modules[f"{PKG}.sensor"]
ha_dt = sys.modules["homeassistant.util.dt"]
