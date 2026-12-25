def safe_float(value, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def clamp(value, low: float, high: float, default: float) -> float:
    return max(low, min(high, safe_float(value, default)))


def safe_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return bool(value)


def safe_text(value, limit: int = 600) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def safe_dict(value) -> dict:
    return value if isinstance(value, dict) else {}
