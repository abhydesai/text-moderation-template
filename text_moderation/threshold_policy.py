"""Loads a policy file and decides a verdict from a text's scores."""

import math
import tomllib
from collections.abc import Mapping
from pathlib import Path

from text_moderation.moderation_types import (
    CategoryThresholds,
    InvalidPolicy,
    Policy,
    Reason,
    Verdict,
)

_TEXT_KEYS = ("version", "owner", "classifier", "model")
_MAY_NOT_BE_EMPTY = ("version", "owner")
_TOP_LEVEL_KEYS = frozenset({*_TEXT_KEYS, "retries", "thresholds"})
_THRESHOLD_KEYS = frozenset({"flag_at", "block_at"})


def load_policy(path: Path) -> Policy:
    """Read a policy from a TOML file, or raise `InvalidPolicy`."""
    try:
        with path.open("rb") as file:
            raw = tomllib.load(file)
    except OSError as error:
        raise InvalidPolicy(f"the file cannot be read: {error.strerror}") from error
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        # TOML is UTF-8, so a file in another encoding is not valid TOML either.
        raise InvalidPolicy(f"the file is not valid TOML: {error}") from error
    _refuse_unknown_keys(raw, _TOP_LEVEL_KEYS, "the policy")
    for key in sorted(_TOP_LEVEL_KEYS - raw.keys()):
        raise InvalidPolicy(f"`{key}` is missing")
    text = {key: _text(key, raw[key]) for key in _TEXT_KEYS}
    return Policy(
        version=text["version"],
        owner=text["owner"],
        classifier=text["classifier"],
        model=text["model"],
        retries=_retries(raw["retries"]),
        thresholds=_thresholds(raw["thresholds"]),
    )


def decide(
    scores: Mapping[str, float], policy: Policy
) -> tuple[Verdict, tuple[Reason, ...]]:
    """Return the verdict the scores give, and the categories that reached it."""
    thresholds = policy.thresholds
    blocking = _reached(scores, {c: t.block_at for c, t in thresholds.items()})
    if blocking:
        return Verdict.BLOCK, blocking
    flagging = _reached(scores, {c: t.flag_at for c, t in thresholds.items()})
    if flagging:
        return Verdict.FLAG, flagging
    return Verdict.ALLOW, ()


def _reached(
    scores: Mapping[str, float], thresholds: Mapping[str, float | None]
) -> tuple[Reason, ...]:
    return tuple(
        Reason(category, scores[category], threshold)
        for category, threshold in sorted(thresholds.items())
        if threshold is not None and scores[category] >= threshold
    )


def _refuse_unknown_keys(
    table: Mapping[str, object], known: frozenset[str], where: str
) -> None:
    unknown = sorted(table.keys() - known)
    if unknown:
        raise InvalidPolicy(f"{where} has an unknown key `{unknown[0]}`")


def _text(key: str, value: object) -> str:
    if not isinstance(value, str):
        raise InvalidPolicy(f"`{key}` is not text")
    if key in _MAY_NOT_BE_EMPTY and not value.strip():
        raise InvalidPolicy(f"`{key}` is empty")
    return value


def _retries(value: object) -> int:
    # A boolean is an `int` in Python, so it is refused by name.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InvalidPolicy("`retries` is not a whole number of 0 or more")
    return value


def _thresholds(value: object) -> dict[str, CategoryThresholds]:
    if not isinstance(value, dict):
        raise InvalidPolicy("`thresholds` is not a table")
    return {
        category: _category_thresholds(category, table)
        for category, table in value.items()
    }


def _category_thresholds(category: str, table: object) -> CategoryThresholds:
    where = f'thresholds."{category}"'
    if not isinstance(table, dict):
        raise InvalidPolicy(f"`{where}` is not a table")
    _refuse_unknown_keys(table, _THRESHOLD_KEYS, f"`{where}`")
    flag_at = _threshold(f"{where}.flag_at", table.get("flag_at"))
    block_at = _threshold(f"{where}.block_at", table.get("block_at"))
    if flag_at is not None and block_at is not None and flag_at > block_at:
        raise InvalidPolicy(f"`{where}.flag_at` is above its `block_at`")
    return CategoryThresholds(flag_at=flag_at, block_at=block_at)


def _threshold(where: str, value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidPolicy(f"`{where}` is not a number")
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise InvalidPolicy(f"`{where}` is not from 0 to 1")
    return float(value)
