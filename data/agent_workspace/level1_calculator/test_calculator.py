import pytest
from calculator import add, divide, multiply, subtract


def test_add() -> None:
    assert add(2, 3) == 5.0
    assert add(-4, 1.5) == -2.5


def test_subtract() -> None:
    assert subtract(10, 4) == 6.0
    assert subtract(3, 5) == -2.0


def test_multiply() -> None:
    assert multiply(3, 7) == 21.0
    assert multiply(-2, 4.5) == -9.0


def test_divide() -> None:
    assert divide(9, 3) == 3.0
    assert divide(5, 2) == 2.5


def test_divide_by_zero() -> None:
    with pytest.raises(ZeroDivisionError):
        divide(10, 0)


@pytest.mark.parametrize("bad_a,bad_b", [("2", 3), (2, None), (True, 1), (1, False)])
def test_invalid_inputs_rejected(bad_a: object, bad_b: object) -> None:
    with pytest.raises(TypeError):
        add(bad_a, bad_b)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        divide(bad_a, bad_b)  # type: ignore[arg-type]
