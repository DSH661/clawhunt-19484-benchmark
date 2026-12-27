"""Money helpers — ALT implementation: Decimal at the edge, integer cents inside."""
from decimal import Decimal, ROUND_HALF_UP

_CENT = Decimal("0.01")


def cents_to_float(cents: int) -> float:
    return float((Decimal(int(cents)) / Decimal(100)).quantize(_CENT, rounding=ROUND_HALF_UP))


def line_total(cents_per_unit: int, quantity: int) -> float:
    return cents_to_float(int(cents_per_unit) * int(quantity))


def order_total(lines: list[tuple[int, int]]) -> float:
    return cents_to_float(sum(int(c) * int(q) for c, q in lines))


def format_money(value: float) -> str:
    return f"{Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)}"
