"""Rules 7, 8 and 11: the decision, its reasons and what a policy file is refused for."""

import re
from pathlib import Path

import pytest

from text_moderation.moderation_types import (
    CategoryThresholds,
    InvalidPolicy,
    Policy,
    Reason,
    Verdict,
)
from text_moderation.threshold_policy import decide, load_policy

EXAMPLE_POLICY = Path(__file__).parent.parent / "policy.example.toml"

VALID_POLICY = """\
version = "1"
owner = "an owner"
classifier = "scripted"
model = "scripted-1"
retries = 2

[thresholds."insult"]
flag_at = 0.5
block_at = 0.9

[thresholds."spam"]
flag_at = 0.3

[thresholds."threat"]
"""


def policy_of(**thresholds: tuple[float | None, float | None]) -> Policy:
    """A policy whose categories each have a (flag_at, block_at) pair."""
    return Policy(
        version="1",
        owner="an owner",
        classifier="scripted",
        model="scripted-1",
        retries=2,
        thresholds={
            category: CategoryThresholds(flag_at, block_at)
            for category, (flag_at, block_at) in thresholds.items()
        },
    )


def write_policy(folder: Path, content: str) -> Path:
    path = folder / "policy.toml"
    path.write_text(content, encoding="utf-8")
    return path


def test_a_score_equal_to_the_flag_threshold_gives_flag() -> None:
    verdict, reasons = decide({"insult": 0.5}, policy_of(insult=(0.5, 0.9)))
    assert verdict is Verdict.FLAG
    assert reasons == (Reason("insult", 0.5, 0.5),)


def test_a_score_equal_to_the_block_threshold_gives_block() -> None:
    verdict, reasons = decide({"insult": 0.9}, policy_of(insult=(0.5, 0.9)))
    assert verdict is Verdict.BLOCK
    assert reasons == (Reason("insult", 0.9, 0.9),)


def test_a_score_just_below_the_flag_threshold_gives_allow() -> None:
    assert decide({"insult": 0.4999}, policy_of(insult=(0.5, 0.9))) == (Verdict.ALLOW, ())


def test_scores_below_every_threshold_give_allow_with_no_reasons() -> None:
    policy = policy_of(insult=(0.5, 0.9), spam=(0.3, None))
    assert decide({"insult": 0.1, "spam": 0.2}, policy) == (Verdict.ALLOW, ())


def test_a_category_with_no_block_threshold_flags_at_the_highest_score() -> None:
    verdict, reasons = decide({"spam": 1.0}, policy_of(spam=(0.3, None)))
    assert verdict is Verdict.FLAG
    assert reasons == (Reason("spam", 1.0, 0.3),)


def test_a_category_with_no_threshold_allows_the_highest_score() -> None:
    assert decide({"threat": 1.0}, policy_of(threat=(None, None))) == (Verdict.ALLOW, ())


def test_a_category_with_only_a_block_threshold_allows_a_score_below_it() -> None:
    assert decide({"threat": 0.8}, policy_of(threat=(None, 0.9))) == (Verdict.ALLOW, ())


def test_a_block_in_one_category_wins_over_a_flag_in_an_earlier_one() -> None:
    policy = policy_of(insult=(0.5, None), threat=(0.5, 0.9))
    verdict, reasons = decide({"insult": 0.6, "threat": 0.95}, policy)
    assert verdict is Verdict.BLOCK
    assert reasons == (Reason("threat", 0.95, 0.9),)


def test_a_score_of_0_reaches_a_threshold_of_0() -> None:
    verdict, reasons = decide({"insult": 0.0}, policy_of(insult=(0.0, None)))
    assert verdict is Verdict.FLAG
    assert reasons == (Reason("insult", 0.0, 0.0),)


def test_the_reasons_of_a_flag_are_ordered_by_category() -> None:
    policy = policy_of(spam=(0.3, None), insult=(0.5, 0.9), threat=(0.2, None))
    verdict, reasons = decide({"spam": 0.6, "threat": 0.1, "insult": 0.7}, policy)
    assert verdict is Verdict.FLAG
    assert reasons == (Reason("insult", 0.7, 0.5), Reason("spam", 0.6, 0.3))


def test_the_reasons_of_a_block_are_every_blocking_category_in_order() -> None:
    policy = policy_of(threat=(0.5, 0.8), insult=(0.5, 0.9), spam=(0.3, 0.9))
    scores = {"threat": 0.85, "insult": 0.99, "spam": 0.6}
    verdict, reasons = decide(scores, policy)
    assert verdict is Verdict.BLOCK
    assert reasons == (Reason("insult", 0.99, 0.9), Reason("threat", 0.85, 0.8))


def test_a_valid_policy_file_loads(tmp_path: Path) -> None:
    assert load_policy(write_policy(tmp_path, VALID_POLICY)) == Policy(
        version="1",
        owner="an owner",
        classifier="scripted",
        model="scripted-1",
        retries=2,
        thresholds={
            "insult": CategoryThresholds(flag_at=0.5, block_at=0.9),
            "spam": CategoryThresholds(flag_at=0.3, block_at=None),
            "threat": CategoryThresholds(flag_at=None, block_at=None),
        },
    )


def test_thresholds_of_0_and_1_and_an_equal_pair_load(tmp_path: Path) -> None:
    content = VALID_POLICY.replace("flag_at = 0.3", "flag_at = 0\nblock_at = 1").replace(
        "flag_at = 0.5", "flag_at = 0.9"
    )
    thresholds = load_policy(write_policy(tmp_path, content)).thresholds
    assert thresholds["spam"] == CategoryThresholds(flag_at=0.0, block_at=1.0)
    assert thresholds["insult"] == CategoryThresholds(flag_at=0.9, block_at=0.9)


# Each case replaces one part of the valid policy, and names what the error must mention.
REFUSED = [
    pytest.param('version = "1"\n', "", "version", id="no version"),
    pytest.param('owner = "an owner"\n', "", "owner", id="no owner"),
    pytest.param('classifier = "scripted"\n', "", "classifier", id="no classifier"),
    pytest.param('model = "scripted-1"\n', "", "model", id="no model"),
    pytest.param("retries = 2\n", "", "retries", id="no retries"),
    pytest.param("retries = 2", "retries = 2\ncolour = 1", "colour", id="an unknown key"),
    pytest.param("flag_at = 0.5", "flag_att = 0.5", "flag_att", id="a misspelt flag_at"),
    pytest.param("block_at", "block_above", "block_above", id="a misspelt block_at"),
    pytest.param('version = "1"', 'version = ""', "version", id="an empty version"),
    pytest.param('owner = "an owner"', 'owner = " "', "owner", id="a blank owner"),
    pytest.param(
        'version = "1"', "version = 2026-12-05", "version", id="a version that is a date"
    ),
    pytest.param('model = "scripted-1"', "model = 1", "model", id="a model not text"),
    pytest.param("retries = 2", "retries = -1", "retries", id="retries below 0"),
    pytest.param("retries = 2", "retries = 1.5", "retries", id="retries not whole"),
    pytest.param("retries = 2", "retries = true", "retries", id="retries a boolean"),
    pytest.param("retries = 2", 'retries = "2"', "retries", id="retries as text"),
    pytest.param("flag_at = 0.5", "flag_at = true", "flag_at", id="a boolean threshold"),
    pytest.param("flag_at = 0.5", 'flag_at = "0.5"', "flag_at", id="a threshold as text"),
    pytest.param("block_at = 0.9", "block_at = inf", "block_at", id="an infinite one"),
    pytest.param("flag_at = 0.5", "flag_at = nan", "flag_at", id="a threshold of nan"),
    pytest.param(
        "block_at = 0.9", "block_at = 1.01", "block_at", id="a threshold over 1"
    ),
    pytest.param("flag_at = 0.3", "flag_at = -0.1", "flag_at", id="a threshold below 0"),
    pytest.param("flag_at = 0.5", "flag_at = 0.95", "above", id="flag_at above block_at"),
    pytest.param("retries = 2", "retries = ", "TOML", id="a file that is not TOML"),
]


@pytest.mark.parametrize(("valid_part", "invalid_part", "mentioned"), REFUSED)
def test_a_policy_file_is_refused_for(
    tmp_path: Path, valid_part: str, invalid_part: str, mentioned: str
) -> None:
    assert valid_part in VALID_POLICY
    content = VALID_POLICY.replace(valid_part, invalid_part)
    with pytest.raises(InvalidPolicy, match=mentioned):
        load_policy(write_policy(tmp_path, content))


NOT_TABLES = [
    pytest.param("", "`thresholds` is missing", id="no thresholds"),
    pytest.param("thresholds = 0.5", "`thresholds` is not a table", id="a number"),
    pytest.param(
        "[thresholds]\nthreat = 0.5",
        'thresholds."threat"` is not a table',
        id="a category that is a number",
    ),
]


@pytest.mark.parametrize(("thresholds", "message"), NOT_TABLES)
def test_a_policy_file_is_refused_when_its_thresholds_are(
    tmp_path: Path, thresholds: str, message: str
) -> None:
    content = VALID_POLICY.split("[thresholds")[0] + thresholds + "\n"
    with pytest.raises(InvalidPolicy, match=re.escape(message)):
        load_policy(write_policy(tmp_path, content))


def test_a_policy_file_that_is_not_utf_8_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "policy.toml"
    path.write_bytes(VALID_POLICY.replace("an owner", "Ren\u00e9e").encode("cp1252"))
    with pytest.raises(InvalidPolicy, match="TOML"):
        load_policy(path)


def test_a_path_with_no_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(InvalidPolicy, match="cannot be read"):
        load_policy(tmp_path / "no-such-policy.toml")


def test_the_example_policy_loads_with_the_values_the_spec_lists() -> None:
    policy = load_policy(EXAMPLE_POLICY)
    blocking = {c for c, t in policy.thresholds.items() if t.block_at is not None}
    assert policy.classifier == "openai-moderation"
    assert policy.model == "omni-moderation-2024-09-26"
    assert policy.retries == 2
    assert len(policy.thresholds) == 13
    assert {t.flag_at for t in policy.thresholds.values()} == {0.5}
    assert blocking == {"harassment/threatening", "hate/threatening", "sexual/minors"}
    assert {policy.thresholds[c].block_at for c in blocking} == {0.9}
