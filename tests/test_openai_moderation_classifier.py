"""The OpenAI classifier, with the SDK answered from a script: rules 24, 25 and 26."""

import json
import traceback
from collections.abc import Callable
from pathlib import Path

import httpx2
import pytest
from openai import OpenAI

from text_moderation.moderation_types import ClassifierError, ClassifierNotSetUp, Scores
from text_moderation.openai_moderation_classifier import (
    OPENAI_CATEGORIES,
    OpenAIModerationClassifier,
    build_openai_client,
)
from text_moderation.threshold_policy import load_policy

KEY = "sk-a-made-up-key"
TEXT = "the text that is scored"
MODEL = "omni-moderation-2024-09-26"
EXAMPLE_POLICY = Path(__file__).parent.parent / "policy.example.toml"
SCORES = {category: 0.01 for category in OPENAI_CATEGORIES} | {"self-harm/intent": 0.8}

Answer = Callable[[httpx2.Request], httpx2.Response]


def moderation_body(**changes: object) -> dict[str, object]:
    """The API's JSON for one text. It says `flagged` is false whatever the scores."""
    result = {
        "flagged": False,
        "categories": {category: False for category in OPENAI_CATEGORIES},
        "category_scores": SCORES,
        "category_applied_input_types": {category: ["text"] for category in SCORES},
    }
    body: dict[str, object] = {"id": "modr-1", "model": MODEL, "results": [result]}
    return body | changes


def error_body(message: str) -> dict[str, object]:
    return {"error": {"message": message, "type": "invalid_request_error"}}


class ScriptedTransport:
    """Answers each request from one function and keeps the requests it was sent."""

    def __init__(self, answer: Answer) -> None:
        self._answer = answer
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self._answer(request)


def classifier_answered_by(
    answer: Answer,
) -> tuple[OpenAIModerationClassifier, ScriptedTransport]:
    transport = ScriptedTransport(answer)
    http_client = httpx2.Client(transport=httpx2.MockTransport(transport))
    classifier = OpenAIModerationClassifier(
        MODEL, lambda: build_openai_client(KEY, http_client)
    )
    return classifier, transport


def answering(status: int, body: object) -> Answer:
    return lambda request: httpx2.Response(status, json=body)


def test_it_sends_the_model_and_the_one_text_and_returns_the_apis_scores() -> None:
    classifier, transport = classifier_answered_by(answering(200, moderation_body()))
    scores = classifier.score(TEXT)
    assert scores == Scores(SCORES, model_reported=MODEL)
    assert scores.by_category.keys() == classifier.categories
    (request,) = transport.requests
    assert request.url.path == "/v1/moderations"
    assert json.loads(request.content) == {"model": MODEL, "input": TEXT}


def test_the_model_reported_is_the_responses_not_the_one_asked_for() -> None:
    body = moderation_body(model="omni-moderation-latest")
    classifier, _ = classifier_answered_by(answering(200, body))
    assert classifier.score(TEXT).model_reported == "omni-moderation-latest"
    assert classifier.model == MODEL


def test_the_client_has_retries_off_and_a_limit_of_ten_seconds() -> None:
    classifier, transport = classifier_answered_by(answering(500, error_body("down")))
    with pytest.raises(ClassifierError, match="http_500"):
        classifier.score(TEXT)
    (request,) = transport.requests
    assert set(request.extensions["timeout"].values()) == {10.0}


def test_no_client_is_made_until_the_first_text_is_scored() -> None:
    made = []
    transport = httpx2.MockTransport(answering(200, moderation_body()))

    def make_client() -> OpenAI:
        made.append(1)
        return build_openai_client(KEY, httpx2.Client(transport=transport))

    classifier = OpenAIModerationClassifier(MODEL, make_client)
    assert made == []
    classifier.score(TEXT)
    classifier.score(TEXT)
    assert made == [1]


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_is_a_classifier_that_is_not_set_up(status: int) -> None:
    body = error_body(f"Incorrect API key provided: {KEY}")
    classifier, _ = classifier_answered_by(answering(status, body))
    with pytest.raises(ClassifierNotSetUp) as raised:
        classifier.score(TEXT)
    assert raised.value.reason == f"http_{status}"


def time_out(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ReadTimeout(f"timed out on {TEXT}", request=request)


def refuse_the_connection(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError(f"no route for {TEXT}", request=request)


def not_json(request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, content=b'{"results": [', headers=JSON)


JSON = {"content-type": "application/json"}
ONE_RESULT = {"category_scores": SCORES}
FAILURES = {
    "a timeout": (time_out, "timeout"),
    "no connection": (refuse_the_connection, "unreachable"),
    "a 500": (answering(500, error_body(f"failed on {TEXT}")), "http_500"),
    "a 429": (answering(429, error_body("slow down")), "http_429"),
    "a body that is not JSON": (not_json, "malformed_response"),
    "a body that is a list": (answering(200, [1, 2]), "malformed_response"),
    "no results": (answering(200, {"model": MODEL}), "malformed_response"),
    "two results": (
        answering(200, moderation_body(results=[ONE_RESULT, ONE_RESULT])),
        "malformed_response",
    ),
    "a result with no scores": (
        answering(200, moderation_body(results=[{"flagged": True}])),
        "malformed_response",
    ),
    "no model": (answering(200, moderation_body(model=None)), "malformed_response"),
}


@pytest.mark.parametrize(
    ("answer", "code"), list(FAILURES.values()), ids=list(FAILURES.keys())
)
def test_a_failed_call_is_a_classifier_error_with_its_code(
    answer: Answer, code: str
) -> None:
    classifier, _ = classifier_answered_by(answer)
    with pytest.raises(ClassifierError) as raised:
        classifier.score(TEXT)
    assert type(raised.value) is ClassifierError
    assert raised.value.reason == code


@pytest.mark.parametrize(
    "answer",
    [
        answering(401, error_body(f"Incorrect API key provided: {KEY}")),
        answering(500, error_body(f"failed on {TEXT}")),
        time_out,
        refuse_the_connection,
    ],
    ids=["a refused key", "a 500", "a timeout", "no connection"],
)
def test_a_classifier_error_shows_neither_the_key_nor_the_text(answer: Answer) -> None:
    classifier, _ = classifier_answered_by(answer)
    with pytest.raises(ClassifierError) as raised:
        classifier.score(TEXT)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None
    shown = "".join(traceback.format_exception(raised.value))
    assert KEY not in shown
    assert TEXT not in shown


def test_the_example_policy_names_this_classifier_its_model_and_its_categories() -> None:
    policy = load_policy(EXAMPLE_POLICY)
    classifier = OpenAIModerationClassifier(
        policy.model, lambda: build_openai_client(KEY)
    )
    assert policy.classifier == classifier.name == "openai-moderation"
    assert policy.model == "omni-moderation-2024-09-26"
    assert policy.thresholds.keys() == classifier.categories
    assert len(classifier.categories) == 13
