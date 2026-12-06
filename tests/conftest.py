"""Settings for every test."""

import socket

import pytest

# The contract tests are in a module pytest does not collect, so it is named here for
# a failed `assert` in it to show the values compared.
pytest.register_assert_rewrite("tests.moderation_store_contract")


@pytest.fixture(autouse=True)
def refuse_network_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule 28: any connection a test opens fails."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the tests open no network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
