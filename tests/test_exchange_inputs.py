from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tasks.base import make_enkephalin_module as exchange


@pytest.fixture
def game(monkeypatch):
    state = SimpleNamespace(price=26, declined=None, transitions={26: 52, 52: 78}, paid=[])

    def find(asset, **kwargs):
        if "lunacy_spend_" in asset:
            return (611, 292) if asset == exchange._price_asset(state.price) else None
        return None

    def click(asset, **kwargs):
        assert kwargs["offset"] is False
        if asset == exchange._CONFIRM:
            if state.price == state.declined:
                return False
            state.paid.append(state.price)
            state.price = state.transitions.get(state.price, state.price)
        return True

    monkeypatch.setattr(exchange, "auto", SimpleNamespace(
        take_screenshot=Mock(return_value=object()),
        find_element=Mock(side_effect=find),
        click_element=Mock(side_effect=click),
    ))
    monkeypatch.setattr(exchange, "cfg", SimpleNamespace(Dr_Grandet_mode=False))
    monkeypatch.setattr(exchange, "make_enkephalin_module", Mock(return_value=True))
    monkeypatch.setattr(exchange, "sleep", lambda _: None)
    monkeypatch.setattr(exchange, "retry", lambda: None)
    return state


def test_missing_second_confirmation_never_advances_to_third(game):
    game.declined = 52
    assert exchange.lunacy_to_enkephalin(times=3) is False
    assert game.paid == [26]
    assert game.price == 52
    assert exchange.auto.click_element.call_count == 5


def test_already_sent_purchase_is_not_replayed_when_screen_does_not_update(game):
    game.price = 52
    game.transitions.clear()
    assert exchange.lunacy_to_enkephalin(times=3) is False
    assert game.paid == [52]


def test_daily_limit_does_not_buy_the_next_tier(game):
    game.price = 52
    assert exchange.lunacy_to_enkephalin(times=2) is True
    assert game.paid == [52]
    assert game.price == 78


def test_module_workflow_stops_if_max_has_no_confirm(monkeypatch):
    clicked = []

    def click(asset, **kwargs):
        assert kwargs["offset"] is False
        clicked.append(asset)
        return asset == exchange._MAX

    monkeypatch.setattr(exchange, "auto", SimpleNamespace(
        take_screenshot=lambda: object(),
        get_restore_time=lambda: None,
        mouse_to_blank=lambda: None,
        find_element=lambda asset, **_: asset in {exchange._USE_LUNACY, exchange._MAX},
        click_element=click,
    ))
    monkeypatch.setattr(exchange, "cfg", SimpleNamespace(skip_enkephalin=False))
    monkeypatch.setattr(exchange, "_module_has_insufficient_energy", lambda: False)
    monkeypatch.setattr(exchange, "sleep", lambda _: None)
    retry = Mock()
    monkeypatch.setattr(exchange, "retry", retry)
    assert exchange.make_enkephalin_module() is False
    assert clicked == [exchange._MAX, exchange._CONFIRM, exchange._CONFIRM, exchange._CONFIRM]
    retry.assert_not_called()


def test_insufficient_energy_closes_the_panel_without_confirm(monkeypatch):
    click = Mock(return_value=True)
    monkeypatch.setattr(exchange, "auto", SimpleNamespace(
        take_screenshot=lambda: object(),
        get_restore_time=lambda: None,
        mouse_to_blank=lambda: None,
        find_element=lambda asset, **_: asset in {exchange._USE_LUNACY, exchange._MAX},
        click_element=click,
    ))
    monkeypatch.setattr(exchange, "cfg", SimpleNamespace(skip_enkephalin=False))
    monkeypatch.setattr(exchange, "_module_has_insufficient_energy", lambda: True)
    assert exchange.make_enkephalin_module() is True
    click.assert_called_once_with(exchange._CANCEL, offset=False)
