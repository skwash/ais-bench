from __future__ import annotations

from importlib import import_module

from ais_bench.adapters.base import Adapter

REGISTRY = {
    "pyais": ("ais_bench.adapters.pyais_adapter", "PyaisAdapter"),
    "libais": ("ais_bench.adapters.libais_adapter", "LibaisAdapter"),
    "marlin": ("ais_bench.adapters.marlin_adapter", "MarlinAdapter"),
}

# Distribution name to install for each adapter.
PACKAGES = {"pyais": "pyais", "libais": "libais", "marlin": "marlin-py"}


def load_adapter(name: str) -> Adapter:
    """Import the adapter lazily, because each library lives in its own environment."""
    module_name, class_name = REGISTRY[name]
    return getattr(import_module(module_name), class_name)()
