"""Settings for every test."""

import pytest

# The contract tests are in a module pytest does not collect, so it is named here for
# a failed `assert` in it to show the values compared.
pytest.register_assert_rewrite("tests.moderation_store_contract")
