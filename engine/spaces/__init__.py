"""Discover trusted packages in this source tree. Load only the selected adapter."""

from collections.abc import Mapping
from importlib import import_module
from pathlib import Path


class _Adapters(Mapping):
    def __init__(self):
        self._modules = {}
        for package in sorted(Path(__file__).parent.iterdir()):
            name = package.name
            if name.startswith("_") or not name.isidentifier() or package.is_symlink():
                continue
            if (package / "__init__.py").is_file():
                suffix = ".adapter" if (package / "adapter.py").is_file() else ""
                self._modules[name] = f"{__name__}.{name}{suffix}"

    def __getitem__(self, name):
        return import_module(self._modules[name])

    def __iter__(self):
        return iter(self._modules)

    def __len__(self):
        return len(self._modules)

    def __contains__(self, name):
        return name in self._modules


PLUGINS = _Adapters()
