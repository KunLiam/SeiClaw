import pytest

from agent_framework.harness.env_flags import kunclaw_feature_enabled


def test_feature_default_on_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KUNCLAW_TEST_FLAG", raising=False)
    assert kunclaw_feature_enabled("KUNCLAW_TEST_FLAG", default=True) is True


def test_feature_off_when_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KUNCLAW_TEST_FLAG", "0")
    assert kunclaw_feature_enabled("KUNCLAW_TEST_FLAG", default=True) is False


def test_feature_empty_string_uses_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KUNCLAW_TEST_FLAG", "  ")
    assert kunclaw_feature_enabled("KUNCLAW_TEST_FLAG", default=True) is True
