"""Validated basic arithmetic calculator."""

from __future__ import annotations

Number = int | float


def _validate(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be an int or float, got {type(value).__name__}.")
    return float(value)


def add(a: Number, b: Number) -> float:
    return _validate(a, "a") + _validate(b, "b")


def subtract(a: Number, b: Number) -> float:
    return _validate(a, "a") - _validate(b, "b")


def multiply(a: Number, b: Number) -> float:
    return _validate(a, "a") * _validate(b, "b")


def divide(a: Number, b: Number) -> float:
    num = _validate(a, "a")
    den = _validate(b, "b")
    if den == 0:
        raise ZeroDivisionError("Division by zero is not allowed.")
    return num / den
