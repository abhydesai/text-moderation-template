"""The classifier that calls OpenAI's Moderation API through the OpenAI SDK."""

import json
from collections.abc import Callable

import httpx2
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from text_moderation.moderation_types import ClassifierError, ClassifierNotSetUp, Scores

TIME_LIMIT_SECONDS = 10.0

# The names of `category_scores` in the API's response.
OPENAI_CATEGORIES = frozenset(
    {
        "harassment",
        "harassment/threatening",
        "hate",
        "hate/threatening",
        "illicit",
        "illicit/violent",
        "self-harm",
        "self-harm/intent",
        "self-harm/instructions",
        "sexual",
        "sexual/minors",
        "violence",
        "violence/graphic",
    }
)


def build_openai_client(api_key: str, http_client: httpx2.Client | None = None) -> OpenAI:
    """Make the SDK client with retries off and a time limit, or refuse an empty key.

    Retries are the pipeline's. The SDK's defaults would retry and wait far longer
    while the store's write lock is held. The SDK applies the limit to connecting, to
    sending and to each wait for data, not to the call as a whole.

    Left out on purpose: the SDK reads `OPENAI_BASE_URL` from the environment and
    follows a redirect, so the process's own settings decide where a text is sent.
    This function does not check them or pin the address.
    """
    if not api_key:
        raise ClassifierNotSetUp("missing_key")
    return OpenAI(
        api_key=api_key,
        max_retries=0,
        timeout=TIME_LIMIT_SECONDS,
        http_client=http_client,
    )


class OpenAIModerationClassifier:
    """A `Classifier` that scores one text per call with the model it is given."""

    name = "openai-moderation"
    categories = OPENAI_CATEGORIES

    def __init__(self, model: str, make_client: Callable[[], OpenAI]) -> None:
        self.model = model
        self._make_client = make_client
        self._client: OpenAI | None = None

    def score(self, text: str) -> Scores:
        """Return the API's score for each category of one text.

        The error raised has no link to the SDK's own, whose message may quote the key
        or the text: it is made from a failure code and raised outside the handler.
        """
        if self._client is None:
            # Made on the first call, so building a classifier needs no key.
            self._client = self._make_client()
        try:
            answer = self._client.moderations.with_raw_response.create(
                model=self.model, input=text
            )
            scores = _scores_in(json.loads(answer.text))
        except APIStatusError as error:
            failure = _status_failure(error.status_code)
        except APITimeoutError:
            failure = ClassifierError("timeout")
        except APIConnectionError:
            failure = ClassifierError("unreachable")
        # A body that is not JSON.
        except ValueError:
            failure = ClassifierError("malformed_response")
        else:
            if scores is not None:
                return scores
            failure = ClassifierError("malformed_response")
        raise failure


def _status_failure(status: int) -> ClassifierError:
    if status in (401, 403):
        return ClassifierNotSetUp(f"http_{status}")
    return ClassifierError(f"http_{status}")


def _scores_in(body: object) -> Scores | None:
    """Read the one result's scores under the API's names, and the model reported.

    `None` for a body that is not exactly one result with scores and a model.
    `flagged`, `categories` and `category_applied_input_types` are not read: they are
    the provider's policy, and the thresholds are the owner's.
    """
    results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(results, list) or len(results) != 1:
        return None
    result = results[0]
    by_category = result.get("category_scores") if isinstance(result, dict) else None
    model_reported = body.get("model") if isinstance(body, dict) else None
    if not isinstance(by_category, dict) or not isinstance(model_reported, str):
        return None
    return Scores(by_category, model_reported)
