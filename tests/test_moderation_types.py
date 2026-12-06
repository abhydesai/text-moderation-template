"""The contract of the classifier's errors that the pipeline relies on."""

from text_moderation.moderation_types import ClassifierError, ClassifierNotSetUp


def test_a_classifier_error_carries_its_failure_code() -> None:
    error = ClassifierError("timeout")
    assert error.reason == "timeout"
    assert str(error) == "timeout"


def test_a_refused_caller_is_a_classifier_error_with_its_code() -> None:
    error = ClassifierNotSetUp("http_401")
    assert isinstance(error, ClassifierError)
    assert error.reason == "http_401"
