"""Minor-unit helpers (baseline: converts through float, validates weakly)."""
import hashlib
import json

MAX_ABS = 10 ** 30


def parse_amount(value) -> int:
    try:
        amount = int(float(value))
    except (TypeError, ValueError):
        raise ValueError("amount_minor must be a number")
    if abs(amount) > MAX_ABS:
        raise ValueError("amount_minor exceeds the 10^30 limit")
    return amount


def canonical_json(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def h32(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
