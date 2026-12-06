"""Settings for every test."""

import socket

import pytest

# The contract tests are in a module pytest does not collect, so it is named here for
# a failed `assert` in it to show the values compared.
pytest.register_assert_rewrite("tests.moderation_store_contract")


@pytest.fixture(autouse=True)
def refuse_network_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule 28: a test that opens a connection or looks a host name up fails."""

    def refuse(*args: object, **kwargs: object) -> None:
        # `pytest.fail` is not an `Exception`, so code that catches every `Exception`,
        # as the pipeline does around the classifier, does not catch it.
        pytest.fail("the tests open no network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    look_ups = (
        "getaddrinfo",
        "gethostbyname",
        "gethostbyname_ex",
        "gethostbyaddr",
        "getnameinfo",
    )
    for look_up in look_ups:
        monkeypatch.setattr(socket, look_up, refuse)
