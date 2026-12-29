"""Runtime configuration (read from the environment at call time)."""
import os


def dsn() -> str:
    value = os.environ.get("SETTLERAIL_DATABASE_URL")
    if not value:
        raise RuntimeError("SETTLERAIL_DATABASE_URL is not set")
    return value


def operator() -> str:
    return os.environ.get("SETTLERAIL_OPERATOR", "operator-001")
