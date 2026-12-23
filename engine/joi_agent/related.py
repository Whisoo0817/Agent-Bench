"""One-hop references over a space's approved files. No intent classifier."""

import json
from collections import defaultdict
from pathlib import Path


class Related:
    def __init__(self, env, manifest, *, guidance=False, limit=3):
        self.guidance = guidance
        self.limit = limit
        self.edges = defaultdict(list)
        self.titles = {}
        self.rules = {}
        self.kinds = defaultdict(set)
        self.by_kind = defaultdict(list)
        config = json.loads(Path(manifest).read_text(encoding="utf-8"))
        for row in env.read(config["catalog"]):
            for field in config["identifiers"]:
                value = row.get(field)
                if isinstance(value, str) and row.get("kind"):
                    self.kinds[value].add(row["kind"])
        for path, meta in config["documents"].items():
            title, rule, *_ = env.read(path).splitlines()
            if not title.startswith("# ") or not rule or len(rule) > 200:
                raise ValueError(path)
            self.titles[path] = title[2:]
            self.rules[path] = rule
            for src in meta["sources"]:
                if src not in env.files:
                    raise ValueError(src)
                self.edges[src].append(path)
                self.edges[path].append(src)
            for kind in meta.get("kinds", []):
                self.by_kind[kind].append(path)
        for a, b in config["connections"]:
            if a not in self.rules or b not in self.rules:
                raise ValueError((a, b))
            self.edges[a].insert(0, b)
            self.edges[b].insert(0, a)

    def _visible_kinds(self, value):
        # Only match whole, registered IDs/names, including JSON printed as text.
        values = [value]
        while values:
            v = values.pop()
            if isinstance(v, dict):
                values.extend(v.values())
            elif isinstance(v, list):
                values.extend(v)
            elif isinstance(v, str):
                yield from sorted(self.kinds.get(v, ()))
                if v.lstrip().startswith(("[", "{")):
                    try:
                        values.append(json.loads(v))
                    except (ValueError, RecursionError):
                        pass

    def suggest(self, result, seen):
        sources = []
        for name, args in result.get("calls", []):
            if name == "read" and args and isinstance(args[0], str):
                sources.append(args[0].strip("/"))
            elif name.startswith("api."):
                sources.append("api/" + name[4:] + ".md")
        seen.update(sources)
        paths = []
        for kind in self._visible_kinds(result.get("value")):
            paths.extend(self.by_kind.get(kind, ()))
        for src in sources:
            paths.extend(self.edges.get(src, ()))
        # Rule and experience documents first, then back-links to sources.
        links = []
        for path in sorted(dict.fromkeys(paths), key=lambda p: p not in self.rules):
            if path in seen:
                continue
            item = {"path": path, "title": self.titles.get(path, Path(path).name)}
            if self.guidance and path in self.rules:
                item["guidance"] = self.rules[path]
            links.append(item)
            seen.add(path)
            if len(links) >= self.limit:
                break
        return links
