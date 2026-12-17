"""The command line: four items through the commands, rule 19 and the refusals."""

import io
import json
from pathlib import Path

import pytest

from tests.scripted_classifier import ScriptedClassifier, scores_of
from text_moderation.command_line import run
from text_moderation.moderation_types import (
    Classifier,
    ClassifierError,
    ClassifierNotSetUp,
    Scores,
)

EXAMPLE_POLICY = Path(__file__).parent.parent / "policy.example.toml"
# A failure of the item's own, which uses a retry.
MALFORMED = ClassifierError("malformed_response")
SCRIPTED_POLICY = """
version = "policy-1"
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


class CommandLine:
    """Calls `run` with one database file, one policy file and one classifier."""

    def __init__(self, folder: Path, *answers: Scores | Exception) -> None:
        policy_path = folder / "policy.toml"
        policy_path.write_text(SCRIPTED_POLICY)
        self.database = str(folder / "moderation.db")
        self.environ = {
            "MODERATION_DATABASE": self.database,
            "MODERATION_POLICY": str(policy_path),
        }
        self.classifier: Classifier | None = ScriptedClassifier(*answers)

    def __call__(self, *argv: str, text: str = "") -> tuple[int, object]:
        """Run one command and return its exit code and the JSON it printed."""
        stdout = io.StringIO()
        code = run(argv, self.environ, io.StringIO(text), stdout, self.classifier)
        return code, json.loads(stdout.getvalue())

    def submit(self, item_id: str, text: str = "some text") -> object:
        arguments = ("--id", item_id, "--author", "author-1", "--context", "context-1")
        code, entry = self("submit", *arguments, text=text)
        assert code == 0
        return entry

    def verdicts_and_bases(self, item_id: str) -> list[tuple[str, str]]:
        """The verdict and the basis of each entry after the item's claim."""
        _, history = self("history", item_id)
        assert isinstance(history, list)
        claim, *later = [(entry["verdict"], entry["basis"]) for entry in history]
        assert claim == ("hold", "claim")
        return later


def test_four_items_go_through_the_commands_to_their_histories(tmp_path: Path) -> None:
    answers = (
        scores_of(),
        scores_of(insult=0.7),
        scores_of(insult=0.95),
        *[MALFORMED] * 3,
    )
    command_line = CommandLine(tmp_path, *answers)
    for item_id in ("allowed", "flagged", "blocked", "unscored"):
        command_line.submit(item_id)
    assert command_line("retry-held", "--limit", "10")[0] == 0
    code, appended = command_line("retry-held", "--limit", "10")
    assert code == 0
    assert isinstance(appended, list)
    assert [(entry["item_id"], entry["verdict"]) for entry in appended] == [
        ("unscored", "flag")
    ]

    code, queue = command_line("queue", "--limit", "10")
    assert code == 0
    assert isinstance(queue, list)
    assert [(waiting["item_id"], waiting["attempts"]) for waiting in queue] == [
        ("flagged", 1),
        ("unscored", 3),
    ]
    assert queue[0]["text"] == "some text"
    assert queue[0]["scores"] == {"insult": 0.7, "spam": 0.0, "threat": 0.0}
    assert queue[1]["scores"] is None
    assert queue[1]["failure"] == "malformed_response"

    review = ("--reviewer", "reviewer-1", "--verdict")
    assert command_line("review", "flagged", *review, "allow")[0] == 0
    code, blocked = command_line("review", "unscored", *review, "block", "--note", "spam")
    assert code == 0
    assert isinstance(blocked, dict)
    assert (blocked["reviewer_id"], blocked["note"]) == ("reviewer-1", "spam")

    assert command_line.verdicts_and_bases("allowed") == [("allow", "scores")]
    assert command_line.verdicts_and_bases("blocked") == [("block", "scores")]
    assert command_line.verdicts_and_bases("flagged") == [
        ("flag", "scores"),
        ("allow", "review"),
    ]
    assert command_line.verdicts_and_bases("unscored") == [
        ("hold", "classifier_failure"),
        ("hold", "classifier_failure"),
        ("flag", "classifier_failure"),
        ("block", "review"),
    ]
    assert command_line("queue", "--limit", "10") == (0, [])
    assert command_line.submit("unscored") == blocked


def test_the_queue_a_review_and_a_history_need_no_key_and_no_policy(
    tmp_path: Path,
) -> None:
    command_line = CommandLine(tmp_path, scores_of(insult=0.7))
    command_line.submit("item-1")
    command_line.environ = {"MODERATION_DATABASE": command_line.database}
    command_line.classifier = None
    code, queue = command_line("queue", "--limit", "10")
    assert code == 0
    assert isinstance(queue, list)
    assert [waiting["item_id"] for waiting in queue] == ["item-1"]
    review = ("--reviewer", "reviewer-1", "--verdict", "block")
    assert command_line("review", "item-1", *review)[0] == 0
    assert command_line.verdicts_and_bases("item-1") == [
        ("flag", "scores"),
        ("block", "review"),
    ]


def test_an_entry_is_printed_with_every_field_and_its_time_as_text(
    tmp_path: Path,
) -> None:
    command_line = CommandLine(tmp_path, scores_of(insult=0.2, spam=0.3))
    entry = command_line.submit("item-1")
    assert isinstance(entry, dict)
    assert entry.pop("at").endswith("+00:00")
    assert entry == {
        "item_id": "item-1",
        "verdict": "flag",
        "basis": "scores",
        "reasons": [{"category": "spam", "score": 0.3, "threshold": 0.3}],
        "scores": {"insult": 0.2, "spam": 0.3, "threat": 0.0},
        "classifier": "scripted",
        "model_asked": "scripted-1",
        "model_reported": "scripted-1-reported",
        "policy_version": "policy-1",
        "failure": None,
        "reviewer_id": None,
        "note": None,
    }


def test_the_text_is_read_from_standard_input_as_written(tmp_path: Path) -> None:
    command_line = CommandLine(tmp_path, scores_of(insult=0.7))
    written = "  some\u200b   text\n"
    command_line.submit("item-1", text=written)
    _, queue = command_line("queue", "--limit", "10")
    assert isinstance(queue, list)
    assert queue[0]["text"] == written


REVIEW_BY_REVIEWER_1 = ("--reviewer", "reviewer-1", "--verdict")
REFUSALS = {
    "a review of an unknown item": (
        ("review", "item-unknown", *REVIEW_BY_REVIEWER_1, "allow"),
        "ReviewNotPending",
    ),
    "a review with the verdict flag": (
        ("review", "item-1", *REVIEW_BY_REVIEWER_1, "flag"),
        "InvalidReview",
    ),
    "a submission with an empty author": (
        ("submit", "--id", "item-2", "--author", "", "--context", "context-1"),
        "InvalidItem",
    ),
    "a known id with another text": (
        ("submit", "--id", "item-1", "--author", "author-1", "--context", "context-1"),
        "ConflictingItem",
    ),
    "a retry with a refused key": (("retry-held", "--limit", "10"), "ClassifierNotSetUp"),
}


@pytest.mark.parametrize(
    ("argv", "error"), list(REFUSALS.values()), ids=list(REFUSALS.keys())
)
def test_a_refusal_is_printed_as_an_error_and_the_command_returns_1(
    tmp_path: Path, argv: tuple[str, ...], error: str
) -> None:
    answers = (scores_of(insult=0.7), MALFORMED, ClassifierNotSetUp("http_401"))
    command_line = CommandLine(tmp_path, *answers)
    command_line.submit("item-1")
    command_line.submit("item-held")
    code, printed = command_line(*argv, text="another text")
    assert code == 1
    assert isinstance(printed, dict)
    assert printed.keys() == {"error", "message"}
    assert printed["error"] == error
    assert "another text" not in printed["message"]


@pytest.mark.parametrize(
    ("argv", "setting"),
    [
        (("history", "item-1"), "MODERATION_DATABASE"),
        (("retry-held", "--limit", "1"), "MODERATION_POLICY"),
    ],
)
def test_a_command_is_refused_when_its_setting_is_missing(
    tmp_path: Path, argv: tuple[str, ...], setting: str
) -> None:
    command_line = CommandLine(tmp_path)
    del command_line.environ[setting]
    code, printed = command_line(*argv)
    assert code == 1
    assert printed == {"error": "MissingSetting", "message": f"`{setting}` is not set"}


def test_with_no_classifier_passed_and_no_key_the_openai_classifier_holds_the_item(
    tmp_path: Path,
) -> None:
    command_line = CommandLine(tmp_path)
    command_line.environ["MODERATION_POLICY"] = str(EXAMPLE_POLICY)
    command_line.classifier = None
    held = command_line.submit("item-1")
    assert isinstance(held, dict)
    assert (held["verdict"], held["basis"]) == ("hold", "classifier_not_set_up")
    assert held["classifier"] == "openai-moderation"
    assert held["failure"] == "missing_key"


LABELLED_LINES = (
    {"item_id": "insulting", "text": "  an\u200b   insult\n", "harmful_in": ["insult"]},
    {"item_id": "greeting", "text": "a  greeting", "harmful_in": []},
)


class EvaluationFiles:
    """A labelled set of two items in a folder, and where its scores are saved."""

    def __init__(self, folder: Path) -> None:
        self.labelled = folder / "labelled.jsonl"
        self.scores = folder / "scores.jsonl"
        lines = "".join(json.dumps(line) + "\n" for line in LABELLED_LINES)
        self.labelled.write_text(lines, encoding="utf-8")
        self.arguments = ("--labelled", str(self.labelled), "--scores", str(self.scores))

    def saved(self) -> list[str]:
        """The names of the files in the folder other than the labelled set."""
        folder = self.labelled.parent
        return sorted(path.name for path in folder.glob("scores*"))


def test_the_labelled_set_is_scored_as_normalised_text_and_then_evaluated_with_no_key(
    tmp_path: Path,
) -> None:
    files = EvaluationFiles(tmp_path)
    command_line = CommandLine(tmp_path)
    classifier = ScriptedClassifier(scores_of(insult=0.7), scores_of(spam=0.1))
    command_line.classifier = classifier
    del command_line.environ["MODERATION_DATABASE"]
    code, printed = command_line("score-labelled-set", *files.arguments)
    assert (code, printed) == (0, {"scored": 2, "saved_to": str(files.scores)})
    assert classifier.texts == ["an insult", "a greeting"]
    assert files.saved() == ["scores.jsonl"]

    command_line.classifier = None
    code, report = command_line("evaluate", *files.arguments)
    assert code == 0
    assert isinstance(report, dict)
    assert report["verdicts"] == {"allow": 1, "flag": 1, "block": 0}
    assert report["per_threshold"][0] == {
        "category": "insult",
        "kind": "flag",
        "threshold": 0.5,
        "harmful": 1,
        "harmful_below": 0,
        "harmless": 1,
        "harmless_at_or_above": 0,
    }
    candidates = ("--category", "insult", "--thresholds", "0.5,0.8")
    code, counts = command_line("evaluate", *files.arguments, *candidates)
    assert code == 0
    assert isinstance(counts, list)
    assert [(one["kind"], one["threshold"], one["harmful_below"]) for one in counts] == [
        ("candidate", 0.5, 0),
        ("candidate", 0.8, 1),
    ]
    assert not Path(command_line.database).exists()


def test_no_item_is_sent_to_a_classifier_the_policy_is_not_for(tmp_path: Path) -> None:
    files = EvaluationFiles(tmp_path)
    command_line = CommandLine(tmp_path)
    policy = SCRIPTED_POLICY.replace('"scripted-1"', '"scripted-2"')
    Path(command_line.environ["MODERATION_POLICY"]).write_text(policy)
    code, printed = command_line("score-labelled-set", *files.arguments)
    assert code == 1
    assert isinstance(printed, dict)
    assert printed["error"] == "PolicyMismatch"
    assert files.saved() == []


def test_no_item_is_sent_to_a_classifier_with_other_categories_than_the_policys(
    tmp_path: Path,
) -> None:
    files = EvaluationFiles(tmp_path)
    command_line = CommandLine(tmp_path)
    classifier = ScriptedClassifier()
    classifier.categories = frozenset({"insult", "spam"})
    command_line.classifier = classifier
    code, printed = command_line("score-labelled-set", *files.arguments)
    assert code == 1
    assert isinstance(printed, dict)
    assert printed["error"] == "PolicyMismatch"
    assert classifier.texts == []
    assert files.saved() == []


def test_no_item_is_sent_when_the_set_has_a_label_the_policy_lacks(
    tmp_path: Path,
) -> None:
    files = EvaluationFiles(tmp_path)
    mislabelled = {"item_id": "hateful", "text": "a text", "harmful_in": ["hate"]}
    files.labelled.write_text(json.dumps(mislabelled) + "\n", encoding="utf-8")
    command_line = CommandLine(tmp_path)
    code, printed = command_line("score-labelled-set", *files.arguments)
    assert code == 1
    assert isinstance(printed, dict)
    assert printed["error"] == "InvalidEvaluation"
    assert files.saved() == []


@pytest.mark.parametrize("thresholds", ["nan", "0.5,50"])
def test_a_candidate_threshold_that_is_not_from_0_to_1_is_a_wrong_argument(
    tmp_path: Path, thresholds: str
) -> None:
    command_line = CommandLine(tmp_path)
    with pytest.raises(SystemExit):
        command_line("evaluate", "--category", "insult", "--thresholds", thresholds)


UNSAVED = {
    "the classifier fails on an item": MALFORMED,
    "an item's scores lack a category of the policy": Scores({"insult": 0.1}, "a-model"),
}


@pytest.mark.parametrize("second_answer", list(UNSAVED.values()), ids=list(UNSAVED))
def test_no_scores_are_saved_when(
    tmp_path: Path, second_answer: Scores | Exception
) -> None:
    files = EvaluationFiles(tmp_path)
    command_line = CommandLine(tmp_path, scores_of(insult=0.7), second_answer)
    code, printed = command_line("score-labelled-set", *files.arguments)
    assert code == 1
    assert isinstance(printed, dict)
    assert printed["error"] == "InvalidEvaluation"
    assert "a greeting" not in printed["message"]
    assert files.saved() == []


NOT_EVALUATED = {
    "the scores are not saved yet": (),
    "the policy lacks the category": ("--category", "hate", "--thresholds", "0.5"),
    "a category comes with no thresholds": ("--category", "insult"),
}


@pytest.mark.parametrize("more", list(NOT_EVALUATED.values()), ids=list(NOT_EVALUATED))
def test_evaluate_is_refused_when(tmp_path: Path, more: tuple[str, ...]) -> None:
    files = EvaluationFiles(tmp_path)
    command_line = CommandLine(tmp_path, scores_of(), scores_of())
    if more:
        command_line("score-labelled-set", *files.arguments)
    code, printed = command_line("evaluate", *files.arguments, *more)
    assert code == 1
    assert isinstance(printed, dict)
    assert printed["error"] == "InvalidEvaluation"


def test_evaluate_prints_a_report_from_the_committed_files_with_no_key_and_no_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(EXAMPLE_POLICY.parent)
    stdout = io.StringIO()
    environ = {"MODERATION_POLICY": str(EXAMPLE_POLICY)}
    assert run(["evaluate"], environ, io.StringIO(), stdout) == 0
    assert sum(json.loads(stdout.getvalue())["verdicts"].values()) == 100
