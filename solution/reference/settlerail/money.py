"""Integer minor-unit helpers shared by ledger, netting and settlement."""
import hashlib
import json
import re

MAX_ABS = 10 ** 30
_AMOUNT = re.compile(r"^(0|-?[1-9][0-9]*)$")


def parse_amount(value) -> int:
    """Parse a canonical decimal string of minor units into an exact Python int."""
    if not isinstance(value, str):
        raise ValueError("amount_minor must be a string of decimal digits")
    if not _AMOUNT.match(value):
        raise ValueError("amount_minor must be a canonical integer string")
    amount = int(value)
    if amount == 0:
        raise ValueError("amount_minor must be non-zero")
    if abs(amount) > MAX_ABS:
        raise ValueError("amount_minor exceeds the 10^30 limit")
    return amount


def canonical_json(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def h32(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
