"""Quantities with units, so the checker converts and compares in code.

A quantity is a number in SI base units plus a vector of dimension exponents.
Adding or comparing quantities of different dimensions raises `UnitError`,
which the checker reports as a unit failure instead of a wrong number.

Only what engineering deliverables commonly use is covered. Temperatures are
treated as differences (no Celsius/Fahrenheit offsets).
"""

from __future__ import annotations

import dataclasses
import math
import re

# length, mass, time, current, temperature, money
DIMS = ("m", "kg", "s", "A", "K", "$")
NONE = (0, 0, 0, 0, 0, 0)


class UnitError(ValueError):
    """A unit is unknown, or two quantities cannot be combined."""


def _d(**exps: int) -> tuple[int, ...]:
    names = {"m": 0, "kg": 1, "s": 2, "A": 3, "K": 4, "money": 5}
    out = [0] * len(DIMS)
    for name, exp in exps.items():
        out[names[name]] = exp
    return tuple(out)


_LENGTH, _MASS, _TIME, _CURRENT = _d(m=1), _d(kg=1), _d(s=1), _d(A=1)
_FORCE = _d(kg=1, m=1, s=-2)
_PRESSURE = _d(kg=1, m=-1, s=-2)
_ENERGY = _d(kg=1, m=2, s=-2)
_POWER = _d(kg=1, m=2, s=-3)
_VOLT = _d(kg=1, m=2, s=-3, A=-1)
_OHM = _d(kg=1, m=2, s=-3, A=-2)

# name -> (factor to SI base units, dimensions)
UNITS: dict[str, tuple[float, tuple[int, ...]]] = {
    "": (1.0, NONE), "1": (1.0, NONE), "ratio": (1.0, NONE), "pu": (1.0, NONE),
    "%": (0.01, NONE), "percent": (0.01, NONE), "ea": (1.0, NONE),
    "pcs": (1.0, NONE), "count": (1.0, NONE),
    "m": (1.0, _LENGTH), "in": (0.0254, _LENGTH), "ft": (0.3048, _LENGTH),
    "yd": (0.9144, _LENGTH), "mi": (1609.344, _LENGTH),
    "kcmil": (0.5067075e-6, _d(m=2)), "acre": (4046.8564224, _d(m=2)),
    "ha": (1e4, _d(m=2)),
    "L": (1e-3, _d(m=3)), "l": (1e-3, _d(m=3)), "gal": (3.785411784e-3, _d(m=3)),
    "g": (1e-3, _MASS), "t": (1e3, _MASS), "tonne": (1e3, _MASS),
    "lb": (0.45359237, _MASS), "lbm": (0.45359237, _MASS),
    "s": (1.0, _TIME), "sec": (1.0, _TIME), "min": (60.0, _TIME),
    "h": (3600.0, _TIME), "hr": (3600.0, _TIME), "day": (86400.0, _TIME),
    "yr": (31557600.0, _TIME), "year": (31557600.0, _TIME),
    "Hz": (1.0, _d(s=-1)), "rpm": (1 / 60.0, _d(s=-1)),
    "N": (1.0, _FORCE), "lbf": (4.4482216152605, _FORCE),
    "kip": (4448.2216152605, _FORCE), "kgf": (9.80665, _FORCE),
    "Pa": (1.0, _PRESSURE), "bar": (1e5, _PRESSURE),
    "psi": (6894.757293168, _PRESSURE), "ksi": (6894757.293168, _PRESSURE),
    "psf": (47.88025898, _PRESSURE), "ksf": (47880.25898, _PRESSURE),
    "J": (1.0, _ENERGY), "Wh": (3600.0, _ENERGY), "BTU": (1055.05585262, _ENERGY),
    "Btu": (1055.05585262, _ENERGY),
    "W": (1.0, _POWER), "VA": (1.0, _POWER), "var": (1.0, _POWER),
    "hp": (745.69987158227, _POWER), "TR": (3516.8528420667, _POWER),
    "A": (1.0, _CURRENT), "V": (1.0, _VOLT),
    "ohm": (1.0, _OHM), "Ω": (1.0, _OHM), "S": (1.0, _d(kg=-1, m=-2, s=3, A=2)),
    "F": (1.0, _d(kg=-1, m=-2, s=4, A=2)), "H": (1.0, _d(kg=1, m=2, s=-2, A=-2)),
    "K": (1.0, _d(K=1)), "degC": (1.0, _d(K=1)), "°C": (1.0, _d(K=1)),
    "C": (1.0, _d(K=1)), "degF": (5 / 9.0, _d(K=1)), "°F": (5 / 9.0, _d(K=1)),
    "USD": (1.0, _d(money=1)), "$": (1.0, _d(money=1)),
    "gpm": (3.785411784e-3 / 60.0, _d(m=3, s=-1)),
    "cfm": (0.3048**3 / 60.0, _d(m=3, s=-1)),
    "AWG": (1.0, NONE),
}

_PREFIXES = {"n": 1e-9, "u": 1e-6, "µ": 1e-6, "m": 1e-3, "c": 1e-2, "k": 1e3,
             "M": 1e6, "G": 1e9}
_PREFIXABLE = ("m", "g", "s", "A", "V", "W", "VA", "var", "ohm", "Ω", "Pa", "N",
               "J", "Wh", "L", "F", "H", "Hz", "S")
for _base in _PREFIXABLE:
    for _p, _f in _PREFIXES.items():
        _name = _p + _base
        if _name in UNITS:
            continue  # "min", "ft" and the like keep their own meaning
        UNITS[_name] = (UNITS[_base][0] * _f, UNITS[_base][1])
UNITS["kg"] = (1.0, _MASS)

_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
_TOKEN = re.compile(r"^(?P<name>[^\d^\-\s]+?)(?:\^?(?P<exp>-?\d+))?$")


def parse_unit(text: str | None) -> tuple[float, tuple[int, ...]]:
    """Returns `(factor, dims)` for a unit such as `ohm/km`, `kN*m` or `mm2`."""
    text = (text or "").strip().translate(_SUPERSCRIPT)
    if text in UNITS:
        return UNITS[text]
    factor, dims = 1.0, list(NONE)
    parts = text.replace(" per ", "/").split("/")
    for position, part in enumerate(parts):
        sign = 1 if position == 0 else -1
        for token in re.split(r"[*·.\s]+", part.strip().strip("()")):
            if not token or token == "1":
                continue
            match = _TOKEN.match(token)
            if not match or match["name"] not in UNITS:
                raise UnitError(f"unknown unit '{text}'")
            f, d = UNITS[match["name"]]
            exp = sign * int(match["exp"] or 1)
            if abs(exp) > 9:       # "m2024" is a label, not metres to a power
                raise UnitError(f"unknown unit '{text}'")
            factor *= f**exp
            for i, e in enumerate(d):
                dims[i] += e * exp
    return factor, tuple(dims)


def dims_text(dims: tuple[int, ...]) -> str:
    parts = [f"{n}^{e}" if e != 1 else n for n, e in zip(DIMS, dims) if e]
    return "·".join(parts) or "dimensionless"


@dataclasses.dataclass(frozen=True)
class Quantity:
    """A number held in SI base units with its dimensions."""

    si: float
    dims: tuple[int, ...] = NONE

    @classmethod
    def of(cls, value: float, unit: str | None = "") -> "Quantity":
        factor, dims = parse_unit(unit)
        return cls(float(value) * factor, dims)

    def to(self, unit: str | None) -> float:
        """Returns the value in `unit`; raises `UnitError` on a wrong dimension."""
        factor, dims = parse_unit(unit)
        if dims != self.dims:
            raise UnitError(
                f"cannot express {dims_text(self.dims)} in '{unit or '1'}'"
                f" ({dims_text(dims)})")
        return self.si / factor

    def _same(self, other: "Quantity", what: str) -> None:
        if self.dims != other.dims:
            raise UnitError(
                f"cannot {what} {dims_text(self.dims)} and {dims_text(other.dims)}")

    def __add__(self, other):
        other = as_quantity(other)
        self._same(other, "add")
        return Quantity(self.si + other.si, self.dims)

    __radd__ = __add__

    def __sub__(self, other):
        other = as_quantity(other)
        self._same(other, "subtract")
        return Quantity(self.si - other.si, self.dims)

    def __rsub__(self, other):
        return as_quantity(other) - self

    def __mul__(self, other):
        other = as_quantity(other)
        return Quantity(self.si * other.si,
                        tuple(a + b for a, b in zip(self.dims, other.dims)))

    __rmul__ = __mul__

    def __truediv__(self, other):
        other = as_quantity(other)
        if other.si == 0:
            raise ZeroDivisionError("division by zero")
        return Quantity(self.si / other.si,
                        tuple(a - b for a, b in zip(self.dims, other.dims)))

    def __rtruediv__(self, other):
        return as_quantity(other) / self

    def __pow__(self, power):
        power = as_quantity(power)
        if power.dims != NONE:
            raise UnitError("an exponent must be dimensionless")
        exps = tuple(d * power.si for d in self.dims)
        if any(abs(e - round(e)) > 1e-9 for e in exps):
            raise UnitError("that power leaves a fractional dimension")
        return Quantity(self.si**power.si, tuple(int(round(e)) for e in exps))

    def __neg__(self):
        return Quantity(-self.si, self.dims)

    def __pos__(self):
        return self

    def __abs__(self):
        return Quantity(abs(self.si), self.dims)


def as_quantity(value) -> Quantity:
    if isinstance(value, Quantity):
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UnitError(f"{value!r} is not a number")
    return Quantity(float(value), NONE)


def close(a: Quantity, b: Quantity, rel: float = 1e-9, abs_si: float = 0.0) -> bool:
    """Whether two quantities of the same dimension are equal within tolerance."""
    a._same(b, "compare")  # pylint: disable=protected-access
    return math.isclose(a.si, b.si, rel_tol=rel, abs_tol=abs_si)


def compare(a: Quantity, op: str, b: Quantity, rel: float = 1e-9) -> bool:
    """Compares with a small tolerance so 3.0000000001 <= 3 still holds."""
    a._same(b, "compare")  # pylint: disable=protected-access
    equal = math.isclose(a.si, b.si, rel_tol=rel, abs_tol=1e-12)
    if op == "==":
        return equal
    if op == "!=":
        return not equal
    if op == "<=":
        return a.si < b.si or equal
    if op == ">=":
        return a.si > b.si or equal
    if op == "<":
        return a.si < b.si and not equal
    if op == ">":
        return a.si > b.si and not equal
    raise UnitError(f"unknown comparison {op}")


def number_text(value: float) -> str:
    """A number as a person would write it: 3.38, 88, 207.1, 26,910."""
    size = abs(value)
    if size >= 10000:
        text = f"{value:,.0f}"
    elif size >= 100:
        text = f"{value:.1f}"
    elif size >= 1:
        text = f"{value:.2f}"
    else:
        text = f"{value:.3g}"
    if "." in text and "e" not in text:
        text = text.rstrip("0").rstrip(".")
    return text


def show(q: Quantity, unit: str | None) -> str:
    """Formats `q` in `unit`, or in SI base units when `unit` does not fit."""
    try:
        value = q.to(unit)
    except UnitError:
        return f"{number_text(q.si)} [{dims_text(q.dims)}]"
    return f"{number_text(value)} {unit or ''}".strip()
