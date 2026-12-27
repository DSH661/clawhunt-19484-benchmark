"""Money arithmetic helpers.

Defect B2 lives here in the *initial* workspace: totals are computed with
binary floats, so values like 0.1 + 0.2 do not round-trip to exact cents and
the API leaks 0.30000000000000004-style artifacts. The reference solution
switches to integer-cent arithmetic.
"""


def cents_to_float(cents: int) -> float:
    """Convert integer cents to a decimal float (defect: float math)."""
    return cents / 100.0


def line_total(cents_per_unit: int, quantity: int) -> float:
    """Line total in currency units (defect: float multiplication)."""
    return (cents_per_unit / 100.0) * quantity


def order_total(lines: list[tuple[int, int]]) -> float:
    """Order total as the sum of line totals (defect: float summation)."""
    total = 0.0
    for cents_per_unit, quantity in lines:
        total += line_total(cents_per_unit, quantity)
    return total


def format_money(value: float) -> str:
    """Render a money amount with two decimals."""
    return f"{value:.2f}"
