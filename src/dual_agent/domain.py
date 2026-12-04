from __future__ import annotations

from datetime import date

USCC_CHARSET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


def uscc_check_character(first_17: str) -> str:
    if len(first_17) != 17:
        raise ValueError("USCC prefix must contain 17 characters")
    total = 0
    for character, weight in zip(first_17, USCC_WEIGHTS, strict=True):
        try:
            value = USCC_CHARSET.index(character)
        except ValueError as exc:
            raise ValueError(f"invalid USCC character: {character}") from exc
        total += value * weight
    return USCC_CHARSET[(31 - total % 31) % 31]


def is_valid_uscc(value: str | None) -> bool:
    if not value or len(value) != 18:
        return False
    normalized = value.upper()
    try:
        return uscc_check_character(normalized[:17]) == normalized[-1]
    except ValueError:
        return False


def parse_iso_date(value: str | date | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def normalized_value(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).strip().split())
