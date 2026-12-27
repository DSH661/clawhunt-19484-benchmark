"""Money arithmetic helpers (reference solution: exact integer cents).

All amounts are carried as integer cents and converted to currency units
only at the very edge (JSON output), so `0.1 + 0.2` is exactly `0.3`.
"""


def cents_to_float(cents: int) -> float:
    """Convert integer cents to currency units as the nearest float."""
    return cents / 100.0


def line_total(cents_per_unit: int, quantity: int) -> float:
    """Line total in currency units, computed from exact integer cents."""
    return (cents_per_unit * quantity) / 100.0


def order_total(lines: list[tuple[int, int]]) -> float:
    """Order total as the exact sum of integer-cent line totals."""
    total_cents = 0
    for cents_per_unit, quantity in lines:
        total_cents += cents_per_unit * quantity
    return total_cents / 100.0


def format_money(value: float) -> str:
    """Render a money amount with two decimals."""
    return f"{value:.2f}"
