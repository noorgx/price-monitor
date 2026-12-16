"""Price text to cents; the same rule as the Rust fetcher's parse::cents."""

import re


def cents(text: str | None) -> int | None:
    if not text:
        return None
    s = re.sub(r"[^0-9.]", "", text)
    whole, _, frac = s.partition(".")
    if not whole:
        return None
    return int(whole) * 100 + int((frac[:2]).ljust(2, "0"))


def in_stock(text: str | None) -> bool | None:
    if text is None:
        return None
    t = " ".join(text.split()).lower()
    return "in stock" in t and "out of stock" not in t
