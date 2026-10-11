"""A digest of all the code inside one package that a function can reach.

A Source's projection identity must change whenever its title can return something else.
The title function's own text is not enough. Source authors are told to share code, so a title
may call a helper imported from another module, read a module constant, or be built by a
factory that captured a prefix. Any of these can change while the title's own text stays the
same.

``reached_code_digest`` therefore follows what a function reaches inside the package
(``worldreset`` by default), transitively:

- each function: its source text, its defaults and the values its closure captured, then every
  global name its code (and the code nested in it) uses;
- each class: the whole source file of its module, and from there that module's globals;
- each module: its whole source file plus its plain constants (one may be imported from
  elsewhere), and every function, class or module of the package it holds;
- plain values (strings, numbers, containers): a canonical text, with sets sorted so the digest
  is the same in every process;
- code outside the package (the standard library, a dependency): only its qualified name.

It over-approximates: an edited comment, or a change to an unused function of a reached
module, also changes the digest. Each change to the code inside the package is caught, but a
new version of a library the title calls is not.
"""

from __future__ import annotations

import functools
import hashlib
import inspect
import marshal
import re
import types
from typing import Any

_ADDRESS = re.compile(r" at 0x[0-9A-Fa-f]+")       # default object reprs differ in every process
_PLAIN = (str, bytes, int, float, complex, bool, type(None))


def reached_code_digest(function: Any, package: str = "worldreset") -> str:
    """A hex SHA-256 of everything ``function`` reaches inside ``package`` (see the module doc)."""
    walk = _Walk(package)
    root = walk.token(function)
    return hashlib.sha256("\n".join([root, *walk.parts]).encode()).hexdigest()


class _Walk:
    """One traversal: ``parts`` collects the text of each reached code object exactly once."""

    def __init__(self, package: str) -> None:
        self.package = package
        self.parts: list[str] = []
        self.seen: set[int] = set()

    def inside(self, value: Any) -> bool:
        """Whether ``value`` is a module of the package, or was defined in one."""
        if isinstance(value, types.ModuleType):
            name = value.__name__
        else:
            name = getattr(value, "__module__", None)
        return isinstance(name, str) and (name == self.package or name.startswith(self.package + "."))

    def token(self, value: Any, depth: int = 0) -> str:
        """A canonical text for ``value``; reaching code inside the package records its text."""
        def inner(item: Any) -> str:
            return self.token(item, depth + 1)

        if depth > 50:                                  # a container that holds itself
            return "..."
        if isinstance(value, _PLAIN):
            return repr(value)
        if isinstance(value, (list, tuple)):
            return f"{type(value).__name__}[{','.join(map(inner, value))}]"
        if isinstance(value, (set, frozenset)):                  # sorted: set order varies by process
            return f"{type(value).__name__}{{{','.join(sorted(map(inner, value)))}}}"
        if isinstance(value, dict):
            return "dict{" + ",".join(sorted(f"{inner(key)}:{inner(item)}" for key, item in value.items())) + "}"
        if isinstance(value, functools.partial):
            return f"partial({inner(value.func)},{inner(value.args)},{inner(value.keywords)})"
        if isinstance(value, types.MethodType):
            return f"method({inner(value.__func__)},{inner(value.__self__)})"
        if isinstance(value, types.ModuleType):
            if self.inside(value):
                self._module(value)
            return f"module:{value.__name__}"
        name = f"{getattr(value, '__module__', '?')}.{getattr(value, '__qualname__', type(value).__qualname__)}"
        if isinstance(value, types.FunctionType):
            if self.inside(value):
                self._function(value)
            return f"function:{name}"
        if isinstance(value, type):
            if self.inside(value):
                self._module(inspect.getmodule(value))
            return f"class:{name}"
        if self.inside(type(value)):                    # an instance of the package's own class
            inner(type(value))
        return _ADDRESS.sub("", repr(value))

    def _once(self, value: Any) -> bool:
        if id(value) in self.seen:
            return False
        self.seen.add(id(value))
        return True

    def _function(self, function: types.FunctionType) -> None:
        if not self._once(function):
            return
        try:
            text = inspect.getsource(function)
        except (OSError, TypeError):                    # no source file (built at run time)
            text = marshal.dumps(function.__code__).hex()
        cells = []
        for cell in function.__closure__ or ():
            try:
                cells.append(cell.cell_contents)
            except ValueError:                          # a cell not assigned yet
                cells.append("<empty cell>")
        defaults = self.token((function.__defaults__, function.__kwdefaults__))
        self.parts.append(f"function {function.__module__}.{function.__qualname__}\n{text}\n"
                          f"defaults {defaults}\nclosure {self.token(tuple(cells))}")
        scope = function.__globals__
        for name in sorted(_names(function.__code__)):
            if name in scope:
                self.parts.append(f"global {function.__qualname__}.{name} = {self.token(scope[name])}")

    def _module(self, module: types.ModuleType | None) -> None:
        if module is None or not self._once(module):
            return
        try:
            text = inspect.getsource(module)
        except (OSError, TypeError):
            text = "(no source)"
        self.parts.append(f"module {module.__name__}\n{text}")
        for name, value in sorted(vars(module).items()):
            if name.startswith("__"):
                continue
            if isinstance(value, (*_PLAIN, list, tuple, set, frozenset, dict)) or self.inside(value):
                self.parts.append(f"global {module.__name__}.{name} = {self.token(value)}")


def _names(code: types.CodeType) -> set[str]:
    """Every global or attribute name the code and the code nested in it use."""
    names = set(code.co_names)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names |= _names(constant)
    return names
