"""Presentation formatting for monetary amounts."""

from decimal import Decimal


def format_money(
    value: Decimal | float | int, *, decimal_point: str = ".", signed: bool = False
) -> str:
    rendered = format(value, "+.2f" if signed else ".2f")
    return rendered.replace(".", decimal_point)
