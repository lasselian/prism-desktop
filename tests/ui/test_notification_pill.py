import pytest
from PyQt6.QtCore import Qt, QPoint, QSize
from PyQt6.QtWidgets import QWidget

from ui import notifications
from ui.widgets.notification_pill import MIN_WIDTH, Notice, NotificationPill, PillStyle


@pytest.fixture
def pill(qtbot):
    host = QWidget()
    host.resize(800, 400)
    qtbot.addWidget(host)
    host.show()
    pill = NotificationPill(host)
    pill.host = host  # qtbot only holds a weak reference
    return pill


def test_toast_has_close_and_no_question_buttons(pill):
    pill.apply(Notice("hello"), PillStyle())
    assert pill.close_button is not None
    assert pill.confirm_button is None and pill.cancel_button is None
    assert pill.label.text() == "hello"


def test_confirm_has_labelled_buttons_and_no_close(pill):
    pill.apply(Notice("sure?", confirm_text="Remove", cancel_text="Cancel", destructive=True), PillStyle())
    assert pill.confirm_button.text() == "Remove" and pill.cancel_button.text() == "Cancel"
    assert pill.close_button is None


def test_action_button_only_when_asked(pill):
    pill.apply(Notice("x"), PillStyle())
    assert pill.action_button is None
    pill.apply(Notice("x", action_text="What's new", on_action=lambda: None), PillStyle())
    assert pill.action_button.text() == "What's new"


def test_short_message_hugs_its_text_long_one_wraps(pill):
    pill.apply(Notice("Hi"), PillStyle())
    short = pill.size_for(700)
    assert short.width() == MIN_WIDTH
    pill.apply(Notice("word " * 80), PillStyle())
    long = pill.size_for(700)
    assert long.width() == 700 and long.height() > short.height()


def test_finished_reports_once(pill, qtbot):
    pill.apply(Notice("q", confirm_text="Yes"), PillStyle())
    pill.present(QPoint(10, 10), QSize(300, 44))
    outcomes = []
    pill.finished.connect(outcomes.append)
    pill.confirm_button.click()
    pill.cancel_button.click()
    assert outcomes == ["confirm"]
    qtbot.waitUntil(lambda: not pill.isVisible(), timeout=2000)


def test_hover_pauses_countdown(pill, qtbot):
    pill.apply(Notice("x", duration_ms=10000), PillStyle())
    pill.present(QPoint(10, 10), QSize(300, 44))
    pill.start_countdown()
    from PyQt6.QtCore import QEvent
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QEnterEvent

    pill.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    assert pill._countdown.state() == pill._countdown.State.Paused
    pill.leaveEvent(QEvent(QEvent.Type.Leave))
    assert pill._countdown.state() == pill._countdown.State.Running


def test_light_and_glass_paint(pill):
    for style in (PillStyle(dark=False), PillStyle(glass=True), PillStyle(dark=False, glass=True)):
        pill.apply(Notice("x", kind="error"), style)
        pill.resize(300, 44)
        assert not pill.grab().isNull()


class _Dash:
    def __init__(self):
        self.toasts, self.confirms = [], []

    def show_toast(self, message, duration_ms=None, **kw):
        self.toasts.append((message, duration_ms, kw))

    def show_confirm(self, message, on_confirm=None, on_reject=None, **kw):
        self.confirms.append((message, kw))


def test_update_messages_share_a_key():
    d = _Dash()
    notifications.notify_update_restart(d)
    notifications.notify_update_error(d, "boom")
    notifications.notify_download_error(d, "404")
    notifications.notify_update_available(d, "9.9", on_confirm=lambda: None)
    keys = {kw["key"] for _, _, kw in d.toasts} | {d.confirms[0][1]["key"]}
    assert keys == {"update"}


def test_user_caused_questions_are_urgent_and_labelled():
    d = _Dash()
    notifications.notify_delete_shortcut(d, "Kitchen", on_confirm=lambda: None)
    notifications.notify_move_as_1x1(d, 2, 2, 3, on_confirm=lambda: None)
    for _message, kw in d.confirms:
        assert kw["urgent"] and kw["confirm_text"] and kw["cancel_text"]
    assert d.confirms[0][1]["destructive"]


def test_entity_unavailable_goes_to_system_when_hidden():
    d = _Dash()
    notifications.notify_entity_unavailable(d, "Kitchen")
    _, _, kw = d.toasts[0]
    assert kw["system_when_hidden"] and kw["kind"] == "warning"


def test_no_helper_sends_html():
    d = _Dash()
    notifications.notify_entity_unavailable(d, "Kitchen")
    notifications.notify_connection_test_result(d, True, "")
    notifications.notify_download_error(d, "404")
    notifications.notify_geoclue2_missing(d, "sudo dnf install geoclue2")
    for message, _, _ in d.toasts:
        assert "<" not in message, message


def test_plain_text_label(pill):
    pill.apply(Notice("<b>x</b>"), PillStyle())
    assert pill.label.textFormat() == Qt.TextFormat.PlainText
