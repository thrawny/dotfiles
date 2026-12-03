#!/usr/bin/env python3
"""Find where the declarations of Python modules are used.

Reads a request as JSON on stdin: the modules, each with the files it is
declared in, the text of every file that may use one, and every Python path
of the commit. Writes each declaration that is used, with its call sites.

A use is found through the imports of the file it is in:

- `from shop.server import start`, then `start`.
- `import shop.server` or `from shop import server`, then `server.start`.
- In the module's own files, the name itself.

A method is found by its name alone, on any value, in a file that imports the
module. Such a site is marked possible. `Shop.checkout` and `self.checkout`
inside the class are sure.

The roots that imports start from are not known, so `a.b` names a file whose
path ends in `a/b.py` or `a/b/__init__.py`, under a directory that is no
package itself. Run it with `python3 -I`, as pyapi.py.
"""

from __future__ import annotations

import ast
import json
import sys
from dataclasses import dataclass, field
from typing import Any

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(eq=False)
class Symbol:
    module: str
    # "start", or "Shop.checkout" for a method.
    name: str
    file: str
    line: int
    # Per file and line, the site there.
    sites: dict[tuple[str, int], dict[str, Any]] = field(default_factory=dict)


@dataclass(eq=False)
class Target:
    """One module whose uses are looked for."""

    id: str
    files: list[str]
    # Per file, its declarations by name.
    names: dict[str, dict[str, Symbol]] = field(default_factory=dict)
    # The methods, by their own name.
    methods: dict[str, list[Symbol]] = field(default_factory=dict)
    order: list[Symbol] = field(default_factory=list)

    def find(self, file: str, name: str) -> Symbol | None:
        """A declaration by name: the file's own, or one the file re-exports
        from another file of the module."""
        own = self.names.get(file, {}).get(name)
        if own:
            return own
        for other in self.files:
            found = self.names.get(other, {}).get(name)
            if found:
                return found
        return None


def assigned(node: ast.stmt) -> list[str]:
    """The names an assignment defines."""
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    names: list[str] = []
    for target in targets:
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            names += [item.id for item in target.elts if isinstance(item, ast.Name)]
    return names


PROPERTY_DECORATORS = {"property", "cached_property", "setter", "getter", "deleter"}


def is_property(node: FunctionNode) -> bool:
    """Whether a method reads as an attribute, such as under @property."""
    for decorator in node.decorator_list:
        name = dotted(decorator.func if isinstance(decorator, ast.Call) else decorator)
        if name and name.rpartition(".")[2] in PROPERTY_DECORATORS:
            return True
    return False


def declare(target: Target, file: str, tree: ast.Module) -> None:
    names = target.names.setdefault(file, {})

    def add(name: str, line: int) -> Symbol:
        symbol = Symbol(target.id, name, file, line)
        if name not in names:
            names[name] = symbol
            target.order.append(symbol)
        return names[name]

    for node in tree.body:
        if isinstance(node, FunctionNode):
            add(node.name, node.lineno)
        elif isinstance(node, ast.ClassDef):
            add(node.name, node.lineno)
            for member in node.body:
                # A dunder method is called through the class or an operator.
                if isinstance(member, FunctionNode) and not (
                    member.name.startswith("__") and member.name.endswith("__")
                ):
                    method = add(f"{node.name}.{member.name}", member.lineno)
                    # A property's name alone says too little: every `.name`
                    # would match.
                    if not is_property(member):
                        target.methods.setdefault(member.name, []).append(method)
        else:
            for name in assigned(node):
                if name != "__all__":
                    add(name, node.lineno)


def segments(path: str) -> list[str]:
    """A file's path as the parts of its dotted name."""
    parts = path[: -len(".py")].split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return parts


def dotted(node: ast.expr) -> str | None:
    """`a.b.c` for a chain of names, or None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        before = dotted(node.value)
        return f"{before}.{node.attr}" if before else None
    return None


class Scanner(ast.NodeVisitor):
    """Finds the uses in one file."""

    def __init__(self, path: str, targets: list[Target], packages: set[str]) -> None:
        self.path = path
        self.targets = targets
        self.packages = packages
        # The names the file's imports bind to a declaration.
        self.names: dict[str, Symbol] = {}
        # The names and dotted names bound to a module's file.
        self.modules: dict[str, tuple[Target, str]] = {}
        # The files whose names a star import brings in.
        self.stars: list[tuple[Target, str]] = []
        # The modules the file knows: its own, and the ones it imports from.
        self.known: list[Target] = []
        # The file's own declarations, when it is a module's file.
        self.own: dict[str, Symbol] = {}
        self.own_target: Target | None = None
        self.import_lines: dict[str, int] = {}
        self.used: set[str] = set()
        # The functions and classes around the node being read.
        self.scope: list[tuple[str, int, bool]] = []
        # Whether the node being read is in a function's signature.
        self.signature = False
        for target in targets:
            if path in target.files:
                self.own_target = target
                self.know(target)
                self.own = {
                    name: symbol
                    for name, symbol in target.names.get(path, {}).items()
                    if "." not in name
                }

    def know(self, target: Target) -> None:
        if target not in self.known:
            self.known.append(target)

    def resolve(self, parts: list[str], exact: bool) -> tuple[Target, str] | None:
        """The module file a dotted name is, if it is one of a target."""
        for target in self.targets:
            for file in target.files:
                own = segments(file)
                if exact:
                    if parts == own:
                        return target, file
                    continue
                if not parts or own[len(own) - len(parts) :] != parts:
                    continue
                # An import starts at a root, and a root is no package.
                if "/".join(own[: len(own) - len(parts)]) not in self.packages:
                    return target, file
        return None

    def bind(self, node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                found = self.resolve(alias.name.split("."), False)
                if found:
                    self.modules[alias.asname or alias.name] = found
                    self.know(found[0])
            return
        here = self.path.split("/")[:-1]
        parts = node.module.split(".") if node.module else []
        exact = node.level > 0
        if exact:
            if node.level - 1 > len(here):
                return
            parts = here[: len(here) - (node.level - 1)] + parts
        whole = self.resolve(parts, exact)
        for alias in node.names:
            bound = alias.asname or alias.name
            if alias.name == "*":
                if whole:
                    self.stars.append(whole)
                    self.know(whole[0])
                continue
            part = self.resolve([*parts, alias.name], exact)
            if part:
                self.modules[bound] = part
                self.know(part[0])
            elif whole:
                self.know(whole[0])
                symbol = whole[0].find(whole[1], alias.name)
                if symbol:
                    self.names[bound] = symbol
                    self.import_lines[bound] = node.lineno

    def add(self, symbol: Symbol, line: int, possible: bool = False) -> None:
        if symbol.file == self.path and symbol.line == line:
            return
        key = (self.path, line)
        known = symbol.sites.get(key)
        if known:
            # A sure match on a line beats a match by name.
            if not possible:
                known.pop("possible", None)
            return
        site: dict[str, Any] = {"file": self.path, "line": line}
        if possible:
            site["possible"] = True
        functions = [entry for entry in self.scope if entry[2]]
        if self.scope:
            site["within"] = ".".join(entry[0] for entry in self.scope)
            site["start"] = (functions or self.scope)[-1][1]
        symbol.sites[key] = site

    def member(self, symbol: Symbol, name: str) -> Symbol | None:
        """A method of a class that a name is bound to."""
        for target in self.targets:
            if target.id == symbol.module:
                return target.names.get(symbol.file, {}).get(f"{symbol.name}.{name}")
        return None

    def enter(self, node: FunctionNode | ast.ClassDef) -> None:
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.scope.append((node.name, node.lineno, isinstance(node, FunctionNode)))
        for child in ast.iter_child_nodes(node):
            if child in node.decorator_list:
                continue
            # A signature of the module itself is its API, which the view
            # shows already.
            self.signature = isinstance(node, FunctionNode) and (
                child is node.args or child is node.returns
            )
            self.visit(child)
            self.signature = False
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.enter(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.enter(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.enter(node)

    def visit_Name(self, node: ast.Name) -> None:
        if not isinstance(node.ctx, ast.Load):
            return
        bound = self.names.get(node.id)
        if bound:
            self.used.add(node.id)
            self.add(bound, node.lineno)
        elif node.id in self.own:
            if not self.signature:
                self.add(self.own[node.id], node.lineno)
        else:
            for target, file in self.stars:
                symbol = target.find(file, node.id)
                if symbol:
                    self.add(symbol, node.lineno, possible=True)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        line = node.end_lineno or node.lineno
        chain = dotted(node.value)
        if chain and chain in self.modules:
            target, file = self.modules[chain]
            symbol = target.find(file, node.attr)
            if symbol:
                self.add(symbol, line)
            return
        value = node.value
        if isinstance(value, ast.Name):
            owner = self.names.get(value.id) or self.own.get(value.id)
            # self.method() inside the class it belongs to.
            classes = [entry[0] for entry in self.scope if not entry[2]]
            if value.id in ("self", "cls") and classes and self.own_target:
                owner = self.own.get(classes[-1])
                found = self.member(owner, node.attr) if owner else None
                if found:
                    self.add(found, line)
                return
            if owner:
                found = self.member(owner, node.attr)
                if found:
                    self.add(found, line)
                self.generic_visit(node)
                return
        for target in self.known:
            for symbol in target.methods.get(node.attr, []):
                self.add(symbol, line, possible=True)
        self.generic_visit(node)

    def scan(self, tree: ast.Module) -> None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self.bind(node)
        if not self.known:
            return
        self.visit(tree)
        # A name that is imported and never used is passed on to others.
        for name, line in self.import_lines.items():
            if name not in self.used:
                self.add(self.names[name], line)


def symbols(request: dict[str, Any]) -> list[dict[str, Any]]:
    sources: dict[str, str] = request["files"]
    trees: dict[str, ast.Module] = {}
    for path in sorted(sources):
        try:
            trees[path] = ast.parse(sources[path])
        except (SyntaxError, ValueError):
            # A file this Python cannot parse shows no call sites.
            continue
    targets: list[Target] = []
    for module in request["modules"]:
        target = Target(module["id"], [f for f in module["files"] if f in trees])
        for file in target.files:
            declare(target, file, trees[file])
        targets.append(target)
    packages = {
        path.rpartition("/")[0]
        for path in request.get("paths", [])
        if path.rpartition("/")[2] == "__init__.py"
    }
    for path, tree in trees.items():
        Scanner(path, targets, packages).scan(tree)
    out: list[dict[str, Any]] = []
    for target in targets:
        for symbol in target.order:
            if symbol.sites:
                out.append(
                    {
                        "module": symbol.module,
                        "name": symbol.name,
                        "file": symbol.file,
                        "line": symbol.line,
                        "sites": [symbol.sites[key] for key in sorted(symbol.sites)],
                    }
                )
    return out


def main() -> None:
    request = json.load(sys.stdin)
    json.dump({"symbols": symbols(request)}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
