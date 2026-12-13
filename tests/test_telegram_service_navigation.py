"""The active Telegram view owns its navigation and audible message alerts."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import wx

from main_window.content_panels import hide_side_panels, show_side_panel
from main_window.shortcuts import ShortcutsMixin
from telegram.service import TelegramEvent
from tests.test_navigation_communities import _Nav
from tests.test_telegram_panel_commands import Panel
from tests.test_telegram_service import make_service
from ui.dialogs.shortcuts_tab import shortcuts_help_text
from ui.navigation import NavigationPanel
from ui.telegram_panel import TelegramPanel


def panel_for(window, **kwargs):
    panel = Panel()
    panel.main_window = window
    panel.i18n = window.i18n
    panel.visible = False
    panel.IsShownOnScreen = lambda: panel.visible
    panel.Hide = lambda: setattr(panel, "visible", False)
    panel.Show = lambda: setattr(panel, "visible", True)
    for name, value in kwargs.items():
        setattr(panel, name, value)
    return panel


def test_native_navigation_and_help_show_only_telegram_destinations(monkeypatch):
    nav = _Nav(lock_visible=True)
    window = nav.main_window
    window.navigation_panel = nav
    window.settings["keyboard_shortcuts"] = {"main.ID_ALT_4": [2, ord("J")]}
    telegram = panel_for(window, _focus_archive=Mock(), telegram_help_lines=lambda: [])
    window.telegram_panel = telegram
    window.combined_chats_panel = SimpleNamespace(IsShownOnScreen=lambda: False, Hide=Mock(),
                                                 owns_open_conversation=lambda: True)
    window.conversations_panel = SimpleNamespace(conversation=None, Hide=Mock())
    window.content_panel = SimpleNamespace(Layout=Mock())
    nav.rebuild_items()
    assert "channels" in nav._nav_keys

    show_side_panel(window, "telegram_panel")
    assert nav._nav_keys == ["telegram:chats", "telegram:archive", "telegram:calls", "telegram:channels",
                             "telegram:saved_messages", "telegram:blocked_people"]
    archive = window.i18n.t("archived_chats") + " (Ctrl+J)"
    assert nav.nav_list.rows[1] == archive
    assert archive in shortcuts_help_text(window, window.i18n).splitlines()
    assert window.i18n.t("telegram_saved_messages") in nav.nav_list.rows[4]

    nav.on_nav_item_selected(SimpleNamespace(GetIndex=lambda: 1))
    telegram._focus_archive.assert_called_once_with()
    assert telegram.run_navigation_shortcut("main.ID_ALT_4")
    assert telegram._focus_archive.call_count == 2

    help_box = Mock()
    monkeypatch.setattr(wx, "MessageBox", help_box)
    event = SimpleNamespace(GetKeyCode=lambda: wx.WXK_F1, GetModifiers=lambda: wx.MOD_CONTROL)
    NavigationPanel._on_nav_key_down(nav, event)
    assert help_box.call_args.args[0].splitlines() == nav.nav_list.rows

    nav.nav_list.Focus(2)
    nav.rebuild_items()
    assert nav.nav_list.GetFocusedItem() == 2
    telegram._service.authorization_state = "authorizationStateWaitCode"
    nav.rebuild_items()
    assert nav._nav_keys == ["telegram:chats"]
    assert nav.nav_list.GetFocusedItem() == 0
    telegram._focus_archive.reset_mock()
    telegram.run_navigation_row("archive")
    telegram._focus_archive.assert_not_called()

    hide_side_panels(window)
    assert "channels" in nav._nav_keys and "locked" in nav._nav_keys


def test_shared_navigation_offers_explicit_services_and_opens_telegram():
    nav = _Nav()
    window = nav.main_window
    window.navigation_panel = nav
    window.conversations_panel = SimpleNamespace(conversation=None, Hide=Mock())
    window.content_panel = SimpleNamespace(Layout=Mock())
    telegram = panel_for(window, on_show=Mock())
    window.telegram_panel = telegram
    shared = SimpleNamespace(visible=True, on_hide=Mock())
    shared.IsShownOnScreen = lambda: shared.visible
    shared.Hide = lambda: setattr(shared, "visible", False)
    window.combined_chats_panel = shared
    nav.rebuild_items()
    assert nav._nav_keys == ["combined_chats", "telegram", "whatsapp", "settings"]

    nav.on_nav_item_selected(SimpleNamespace(GetIndex=lambda: 1))

    telegram.on_show.assert_called_once_with()
    assert not shared.visible
    assert "telegram:archive" in nav._nav_keys


def test_alt1_stays_in_telegram_even_for_a_chat_opened_from_the_shared_list():
    window = _Nav().main_window
    window._show_whatsapp_chats = Mock()
    telegram = panel_for(window, _focus_chats=Mock())
    telegram.Show()
    window.telegram_panel = telegram
    window.combined_chats_panel = SimpleNamespace(
        IsShownOnScreen=lambda: False, owns_open_conversation=lambda: True, can_show=Mock())

    ShortcutsMixin.on_alt_1(window, None)

    telegram._focus_chats.assert_called_once_with()
    window.combined_chats_panel.can_show.assert_not_called()
    window._show_whatsapp_chats.assert_not_called()


@pytest.mark.parametrize(("update_kind", "notification_kind", "sound_id", "silent", "expected"), [
    ("updateNotificationGroup", "notificationTypeNewMessage", "-1", False, [False, False]),
    ("updateNotificationGroup", "notificationTypeNewMessage", "0", False, [True, True]),
    ("updateNotificationGroup", "notificationTypeNewMessage", "-1", True, [True, True]),
    ("updateNotificationGroup", "notificationTypeNewPushMessage", "252", False, []),
    ("updateNotificationGroup", "notificationTypeNewCall", "-1", False, []),
    ("updateActiveNotifications", "notificationTypeNewMessage", "-1", False, []),
])
def test_tdlib_notifies_of_each_message_and_whether_it_is_silent(
        update_kind, notification_kind, sound_id, silent, expected):
    service, transport, events = make_service()

    def notification(message_id):
        return {"id": message_id + 100, "is_silent": silent, "type": {"@type": notification_kind, "show_preview": False,
                                              "message": {"id": message_id, "chat_id": 5}}}
    update = {"@type": update_kind, "chat_id": 5, "notification_sound_id": sound_id,
              "added_notifications": [notification(1), notification(2)]}
    service.process(update)
    assert events == []  # Not signed in yet.
    service.process({"@type": "updateAuthorizationState", "authorization_state": {
        "@type": "authorizationStateReady"}})
    option = next(request for request in transport.sent if request.get("name") == "notification_group_count_max")
    assert option["value"]["value"] > 0
    events.clear()
    service.process(update)
    assert events == [TelegramEvent("message_notification", {
        "message": {"id": message_id, "chat_id": 5}, "silent": quiet, "show_preview": False,
        "notification_id": message_id + 100})
        for message_id, quiet in enumerate(expected, start=1)]
    events.clear()
    service.process({"@type": "updateNotificationGroup", "chat_id": 5, "removed_notification_ids": [101, 102]})
    assert events == [TelegramEvent("notifications_removed", frozenset((101, 102)))]


def test_startup_reconnects_only_when_there_is_a_saved_telegram_session(tmp_path, monkeypatch):
    monkeypatch.setattr("ui.telegram_panel.data_path", lambda: tmp_path)
    panel = SimpleNamespace(_service=None, IsBeingDeleted=lambda: False, _connect=Mock())
    TelegramPanel.start_background_session(panel)
    panel._connect.assert_not_called()

    session_dir = tmp_path / "telegram"
    session_dir.mkdir()
    (session_dir / "database-key.dpapi").touch()
    TelegramPanel.start_background_session(panel)
    panel._connect.assert_called_once_with()
    panel._service = object()
    TelegramPanel.start_background_session(panel)
    panel._connect.assert_called_once_with()


@pytest.mark.parametrize("provider", ["telegram", "whatsapp"])
@pytest.mark.parametrize("entry", ["list", "shared_notice", "service_notice", "different_chat"])
def test_escape_returns_to_the_list_used_before_opening(provider, entry, monkeypatch):
    from main_window import combined_chats
    from telegram.models import ChatKey
    from telegram.panel_chats import TelegramChatsMixin
    from ui.combined_chats import CombinedChatsPanel
    from ui.conversation_panel.conversation_navigation import ConversationNavigationMixin

    key = ChatKey(provider, "account", 12 if provider == "telegram" else "fixture-chat")
    shared = SimpleNamespace(opened_row=None, notification_key=None,
                             IsShown=lambda: entry in ("shared_notice", "different_chat"),
                             sources=SimpleNamespace(current_chat_key=lambda: key))
    shared.owns_open_conversation = lambda: CombinedChatsPanel.owns_open_conversation(shared)
    window = SimpleNamespace(combined_chats_panel=shared)
    if entry == "list":
        shared.opened_row = SimpleNamespace(key=key)
    else:
        combined_chats.remember_notification_origin(window, key)
    if entry == "different_chat":
        shared.sources.current_chat_key = lambda: ChatKey(provider, "account", 98 if provider == "telegram" else "other")
    open_shared = Mock(return_value=shared)
    monkeypatch.setattr(combined_chats, "open_combined_chats", open_shared)
    panel = SimpleNamespace(main_window=window, _voice_pending=lambda: False,
                            _close_current_chat=Mock(), _show_pane=Mock(),
                            _close_conversation_core=lambda: (True, key.chat_id),
                            _restore_conversation_selection=Mock())
    if provider == "telegram":
        TelegramChatsMixin._on_back(panel)
        assert panel._show_pane.called == (entry in ("service_notice", "different_chat"))
    else:
        monkeypatch.setattr(wx, "CallAfter", lambda f: f())
        monkeypatch.setattr("ui.dialogs.channels.channel_closed", lambda *args: False)
        ConversationNavigationMixin.close_conversation(panel, from_user=True)
        assert panel._restore_conversation_selection.called == (entry in ("service_notice", "different_chat"))
    assert open_shared.called == (entry in ("list", "shared_notice"))
    if entry == "different_chat":
        shared.sources.current_chat_key = lambda: key
        assert not shared.owns_open_conversation()


@pytest.mark.parametrize("provider", ["telegram", "whatsapp"])
def test_explicit_service_switch_forgets_notification(provider, monkeypatch):
    from main_window import window_chrome
    from main_window.window_chrome import WindowChromeMixin
    shared = SimpleNamespace(opened_row=None, notification_key=object(),
                             IsShownOnScreen=lambda: False, owns_open_conversation=lambda: True)
    window = SimpleNamespace(account_id="local", combined_chats_panel=shared, _show_whatsapp_chats=Mock())
    if provider == "telegram":
        monkeypatch.setattr(window_chrome, "TELEGRAM_COMMAND", Mock())
        WindowChromeMixin._on_menu_telegram(window, None)
    else:
        assert WindowChromeMixin._return_to_whatsapp(window, "local")
    assert shared.notification_key is None and shared.opened_row is None


def test_return_focus_selects_the_replied_chat_once(monkeypatch):
    from ui import combined_chats

    focus = Mock()
    monkeypatch.setattr(combined_chats, "focused_index", lambda view: 0)
    monkeypatch.setattr(combined_chats, "focus_row", focus)
    panel = SimpleNamespace(refresh=Mock(), list=object(), _chats=[
        SimpleNamespace(key="old"), SimpleNamespace(key="replied")])
    combined_chats.CombinedChatsPanel.restore_focus(panel, "replied")
    focus.assert_called_once_with(panel.list, 1, take_focus=True)


def test_alt1_in_telegram_forgets_both_shared_origins(monkeypatch):
    from telegram import panel_chats
    shared = SimpleNamespace(opened_row=object(), notification_key=object())
    panel = SimpleNamespace(main_window=SimpleNamespace(combined_chats_panel=shared),
                            auth_pane=SimpleNamespace(IsShown=lambda: False),
                            calls_pane=SimpleNamespace(IsShown=lambda: False),
                            chats_list=object(), _switch_chat_list=Mock())
    monkeypatch.setattr(panel_chats, "focused_index", lambda view: 3)
    focus = Mock()
    monkeypatch.setattr(panel_chats, "focus_row", focus)
    panel_chats.TelegramChatsMixin._focus_chats(panel)
    assert shared.opened_row is None and shared.notification_key is None
    focus.assert_called_once_with(panel.chats_list, 3, take_focus=True)
