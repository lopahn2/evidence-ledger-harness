"""A small, safe expression evaluator over quantities.

Ledger formulas and constraints are written by the model as text, such as

    sqrt(3) * load * length * lookup('cable.r', size) / voltage
    vd <= limits.vd_max

and evaluated here, never with `eval`. Names resolve through a callback, so the
checker decides what `load` means for the entity being checked.
"""

from __future__ import annotations

import ast
import math
from typing import Any, Callable

from .units import NONE, Quantity, UnitError, as_quantity, compare


class ExprError(ValueError):
    """The expression is malformed or uses something that is not allowed."""


class MissingName(ExprError):
    """A name the expression uses has no value."""

    def __init__(self, name: str):
        super().__init__(f"no value for '{name}'")
        self.name = name


Resolver = Callable[[str], Any]
_CMP = {ast.LtE: "<=", ast.GtE: ">=", ast.Lt: "<", ast.Gt: ">", ast.Eq: "==",
        ast.NotEq: "!="}


def _number(value: Any, what: str) -> float:
    q = as_quantity(value)
    if q.dims != NONE:
        raise UnitError(f"{what} needs a dimensionless number")
    return q.si


def _fn_sqrt(x):
    return as_quantity(x) ** 0.5


def _fn_min(*xs):
    qs = [as_quantity(x) for x in xs]
    for q in qs[1:]:
        compare(qs[0], "==", q)  # raises on mixed dimensions
    return min(qs, key=lambda q: q.si)


def _fn_max(*xs):
    qs = [as_quantity(x) for x in xs]
    for q in qs[1:]:
        compare(qs[0], "==", q)
    return max(qs, key=lambda q: q.si)


def _rounder(fn):
    def call(x, unit=""):
        q = as_quantity(x)
        return Quantity.of(fn(q.to(unit)), unit)
    return call


def _fn_round(x, digits=0, unit=""):
    q = as_quantity(x)
    return Quantity.of(round(q.to(unit), int(_number(digits, "round"))), unit)


FUNCTIONS: dict[str, Callable[..., Any]] = {
    "sqrt": _fn_sqrt,
    "abs": lambda x: abs(as_quantity(x)),
    "min": _fn_min,
    "max": _fn_max,
    "round": _fn_round,
    "ceil": _rounder(math.ceil),
    "floor": _rounder(math.floor),
    "q": lambda value, unit="": Quantity.of(_number(value, "q"), unit),
    "value": lambda x, unit="": as_quantity(x).to(unit),
    "sin": lambda x: math.sin(_number(x, "sin")),
    "cos": lambda x: math.cos(_number(x, "cos")),
    "tan": lambda x: math.tan(_number(x, "tan")),
    "acos": lambda x: math.acos(_number(x, "acos")),
    "ln": lambda x: math.log(_number(x, "ln")),
    "log10": lambda x: math.log10(_number(x, "log10")),
    "exp": lambda x: math.exp(_number(x, "exp")),
}
CONSTANTS = {"pi": math.pi, "true": True, "false": False}


def names_in(source: str) -> set[str]:
    """Returns the dotted names an expression reads (functions excluded)."""
    tree = _parse(source)
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    inner = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    found = set()
    for node in ast.walk(tree):
        if id(node) in called or id(node) in inner:
            continue
        name = _dotted(node)
        if name and name not in CONSTANTS:
            found.add(name)
    return found


def _parse(source: str) -> ast.Expression:
    try:
        return ast.parse(source.strip(), mode="eval")
    except SyntaxError as exc:
        raise ExprError(f"cannot parse '{source}': {exc.msg}") from None


def _dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return f"{head}.{node.attr}" if head else None
    return None


def evaluate(source: str, resolve: Resolver, extra: dict[str, Callable] | None = None):
    """Evaluates `source`; returns a `Quantity`, a bool or a string."""
    functions = {**FUNCTIONS, **(extra or {})}

    def walk(node: ast.AST):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (bool, str)):
                return node.value
            if isinstance(node.value, (int, float)):
                return Quantity(float(node.value), NONE)
            raise ExprError(f"constant {node.value!r} is not allowed")
        name = _dotted(node)
        if name is not None:
            if name in CONSTANTS:
                value = CONSTANTS[name]
                return value if isinstance(value, bool) else Quantity(value, NONE)
            value = resolve(name)
            if value is None:
                raise MissingName(name)
            return value
        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return as_quantity(left) + right
            if isinstance(node.op, ast.Sub):
                return as_quantity(left) - right
            if isinstance(node.op, ast.Mult):
                return as_quantity(left) * right
            if isinstance(node.op, ast.Div):
                return as_quantity(left) / right
            if isinstance(node.op, ast.Pow):
                return as_quantity(left) ** right
            raise ExprError("operator not allowed")
        if isinstance(node, ast.UnaryOp):
            value = walk(node.operand)
            if isinstance(node.op, ast.USub):
                return -as_quantity(value)
            if isinstance(node.op, ast.UAdd):
                return as_quantity(value)
            if isinstance(node.op, ast.Not):
                return not _truth(value)
            raise ExprError("operator not allowed")
        if isinstance(node, ast.BoolOp):
            values = [_truth(walk(v)) for v in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.Compare):
            left = walk(node.left)
            for op, right_node in zip(node.ops, node.comparators):
                right = walk(right_node)
                symbol = _CMP.get(type(op))
                if symbol is None:
                    raise ExprError("comparison not allowed")
                if isinstance(left, str) or isinstance(right, str):
                    if symbol not in ("==", "!="):
                        raise ExprError("text only compares with == or !=")
                    same = str(left).strip().lower() == str(right).strip().lower()
                    ok = same if symbol == "==" else not same
                else:
                    ok = compare(as_quantity(left), symbol, as_quantity(right))
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return walk(node.body) if _truth(walk(node.test)) else walk(node.orelse)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in functions:
                raise ExprError(
                    f"function '{getattr(node.func, 'id', '?')}' is not available")
            if node.keywords:
                raise ExprError("keyword arguments are not allowed")
            return functions[node.func.id](*[walk(a) for a in node.args])
        if isinstance(node, ast.Subscript):
            table = _dotted(node.value)
            if table is None or "lookup" not in functions:
                raise ExprError("only a table name can be indexed")
            return functions["lookup"](table, walk(node.slice))
        raise ExprError(f"'{type(node).__name__}' is not allowed in an expression")

    return walk(_parse(source))


def _truth(value) -> bool:
    if isinstance(value, bool):
        return value
    raise ExprError("a condition must compare something (for example a <= b)")
