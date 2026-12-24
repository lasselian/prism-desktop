import pytest
from PyQt6.QtCore import Qt

from ui.widgets.connect_screen import ConnectScreen


@pytest.fixture
def screen(qtbot):
    s = ConnectScreen()
    qtbot.addWidget(s)
    s.show()
    return s


def test_one_button_tries_the_usual_address(screen, qtbot):
    assert screen.address.isHidden() and screen.button.text() == 'Connect to Home Assistant'
    with qtbot.waitSignal(screen.connect_requested) as sig:
        screen.button.click()
    assert sig.args == ['homeassistant.local']


def test_the_same_button_cancels_while_signing_in(screen, qtbot):
    screen.button.click()
    screen.show_waiting()
    assert screen.button.text() == 'Cancel'
    with qtbot.waitSignal(screen.cancelled):
        screen.button.click()


def test_asks_for_the_address_when_nothing_was_found(screen, qtbot):
    screen.button.click()
    screen.show_ready('not_found')
    assert not screen.address.isHidden() and 'homeassistant.local' in screen.message.text()
    screen.address.setText('10.0.0.5')
    with qtbot.waitSignal(screen.connect_requested) as sig:
        qtbot.keyClick(screen.address, Qt.Key.Key_Return)
    assert sig.args == ['10.0.0.5']


@pytest.mark.parametrize("reason", ['', 'not_found', 'timeout', 'failed'])
def test_every_outcome_has_a_text(screen, reason):
    screen.show_ready(reason)
    assert screen.message.text() and not screen.message.text().startswith('connect.')


def test_one_row_keeps_the_address_and_the_button_usable(screen):
    screen.resize(380, 78)
    assert not screen.message.isHidden()
    screen.show_ready('not_found')
    assert screen.message.isHidden() and screen.address.toolTip()
    screen.resize(380, 166)
    assert not screen.message.isHidden()
