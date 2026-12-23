"""Build the visible file tree from one mounted space and its exported functions."""

import inspect
import json
from pathlib import Path

from .text import TEXT


class Environment:
    def __init__(self, plugin):
        root = getattr(plugin, "ONTOLOGY", Path(plugin.__file__).parent / "ontology")
        self.files = {}
        self.functions = {}
        self._mount(root, "ontology", {".json", ".md"})
        if not self.files:
            raise ValueError("Empty ontology")
        self.has_project = hasattr(plugin, "PROJECT")
        if self.has_project:
            self._mount(plugin.PROJECT, "project", {".md", ".js", ".ts", ".json"})
        for func in plugin.EXPORTS:
            name = func.__name__
            doc = inspect.getdoc(func)
            if not doc or name in self.functions:
                raise ValueError(name)
            self.functions[name] = func
            self.files[f"api/{name}.md"] = (
                f"api.{name}{inspect.signature(func)} — {doc}"
            )

    def _mount(self, root, prefix, extensions):
        root = root.resolve()
        for path in sorted(root.rglob("*")):
            if (
                path.suffix in extensions
                and path.is_file()
                and path.resolve().is_relative_to(root)
            ):
                self.files[f"{prefix}/{path.relative_to(root).as_posix()}"] = path

    def ls(self, prefix=""):
        return [p for p in self.files if p.startswith(prefix.strip("/"))]

    def _text(self, key):
        source = self.files[key]
        return (
            source.read_text(encoding="utf-8") if isinstance(source, Path) else source
        )

    def read(self, path):
        key = path.strip("/")
        if key not in self.files:
            raise ValueError(TEXT["file"])
        text = self._text(key)
        return json.loads(text) if key.endswith(".json") else text

    def grep(self, query, prefix=""):
        # Literal matches, best coverage first. JSON records occupy one line each.
        words = set(query.casefold().split())
        hits = []
        for path in self.ls(prefix):
            for i, line in enumerate(self._text(path).splitlines(), 1):
                haystack = f"{path} {line}".casefold()
                score = sum(w in haystack for w in words)
                if score or not words:
                    hits.append((score, f"{path}:{i} {line.strip()}"))
        return [s for _, s in sorted(hits, key=lambda item: -item[0])]

    def invoke(self, name, args):
        builtins = {"ls": self.ls, "read": self.read, "grep": self.grep}
        if name in builtins:
            return builtins[name](*args)
        if name.startswith("api.") and name[4:] in self.functions:
            return self.functions[name[4:]](*args)
        raise ValueError("Unknown function")
