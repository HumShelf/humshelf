"""The hint about a public network, where the Windows firewall blocks phones."""

import sys
import uuid

import pytest

from app.standalone import network_category

_CARD = uuid.UUID("AA15951A-F61D-4346-B038-0D5B9377826E")


@pytest.mark.parametrize(
    ("categories", "expected"), [({_CARD: 0}, True), ({_CARD: 1}, False), ({_CARD: 2}, False), ({}, False)]
)
def test_only_the_public_category_counts(
    monkeypatch: pytest.MonkeyPatch, categories: dict[uuid.UUID, int], expected: bool
) -> None:
    monkeypatch.setattr(network_category.sys, "platform", "win32")
    monkeypatch.setattr(network_category, "_adapter_id", lambda _address: _CARD)
    monkeypatch.setattr(network_category, "_categories", lambda: categories)
    assert network_category.is_public("192.168.1.20") is expected


def test_no_hint_if_windows_does_not_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> dict[uuid.UUID, int]:
        raise OSError("no answer")

    monkeypatch.setattr(network_category.sys, "platform", "win32")
    monkeypatch.setattr(network_category, "_adapter_id", lambda _address: _CARD)
    monkeypatch.setattr(network_category, "_categories", fail)
    assert network_category.is_public("192.168.1.20") is False


def test_no_hint_on_other_systems_or_without_a_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(network_category, "_adapter_id", lambda _address: pytest.fail("not needed"))
    assert network_category.is_public(None) is False
    monkeypatch.setattr(network_category.sys, "platform", "linux")
    assert network_category.is_public("192.168.1.20") is False


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_answers_with_known_categories() -> None:
    assert set(network_category._categories().values()) <= {0, 1, 2}
