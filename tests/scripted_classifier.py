"""A classifier for the tests: it answers from a script and calls no service."""

from text_moderation.moderation_types import Scores


def scores_of(insult: float = 0.0, spam: float = 0.0, threat: float = 0.0) -> Scores:
    """Scores for the scripted classifier's three categories."""
    by_category = {"insult": insult, "spam": spam, "threat": threat}
    return Scores(by_category, model_reported="scripted-1-reported")


class ScriptedClassifier:
    """A `Classifier` that gives one scripted answer per call, in order.

    An answer that is an exception is raised. `texts` holds the texts it was given.
    """

    name = "scripted"
    model = "scripted-1"
    categories = frozenset({"insult", "spam", "threat"})

    def __init__(self, *answers: Scores | Exception) -> None:
        self._answers = list(answers)
        self.texts: list[str] = []

    def score(self, text: str) -> Scores:
        """Return the next scripted scores, or raise the next scripted exception."""
        self.texts.append(text)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
