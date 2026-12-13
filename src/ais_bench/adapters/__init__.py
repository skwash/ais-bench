from __future__ import annotations

from importlib import import_module

from ais_bench.adapters.base import Adapter

REGISTRY = {
    "pyais": ("ais_bench.adapters.pyais_adapter", "PyaisAdapter"),
    "libais-py": ("ais_bench.adapters.libais_py_adapter", "LibaisPyAdapter"),
    "marlin-py": ("ais_bench.adapters.marlin_py_adapter", "MarlinPyAdapter"),
}

# Distribution name to install for each adapter.
PACKAGES = {"pyais": "pyais", "libais-py": "libais", "marlin-py": "marlin-py"}


def load_adapter(name: str, checksum: str = "default") -> Adapter:
    """Import the adapter lazily, because each library lives in its own environment."""
    module_name, class_name = REGISTRY[name]
    return getattr(import_module(module_name), class_name)(checksum)
