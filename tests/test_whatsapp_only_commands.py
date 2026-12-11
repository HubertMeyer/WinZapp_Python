"""While Telegram or the shared list is on screen, no window-wide key or menu
item acts on the hidden WhatsApp session: one that concerns WhatsApp alone says
where it belongs, Ctrl+Alt+Shift+M reads Telegram's chats, and Alt+T in the
shared list is about its selected row. No windows."""

import itertools
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import wx

from core.combined_chats import CombinedChat
from main import MainWindow
from main_window import window_chrome
from main_window.whatsapp_only import outside_whatsapp, refuse_outside_whatsapp, whatsapp_only
from telegram.models import ChatKey
from ui import shortcut_bindings

SCREENS = ("whatsapp", "telegram", "shared")


def window(screen, **attributes):
    def panel(name):
        return SimpleNamespace(IsShownOnScreen=lambda: screen == name, mark_all_chats_read=Mock(),
                               run_navigation_shortcut=Mock(return_value=True))

    return SimpleNamespace(telegram_panel=panel("telegram"), combined_chats_panel=panel("shared"), output=Mock(),
                           settings={}, i18n=SimpleNamespace(t=lambda key: key), **attributes)


@pytest.mark.parametrize("screen", SCREENS)
def test_a_whatsapp_command_runs_only_in_the_whatsapp_session(screen):
    win, handler, event = window(screen), Mock(), object()
    whatsapp_only(win, handler)(event)
    if screen == "whatsapp":
        handler.assert_called_once_with(event)
        win.output.assert_not_called()
        assert not outside_whatsapp(win)
    else:
        handler.assert_not_called()
        win.output.assert_called_once_with("whatsapp_only_command", interrupt=True)


def test_without_telegram_everything_is_whatsapp():
    bare = SimpleNamespace(output=Mock())
    assert not refuse_outside_whatsapp(bare)
    bare.output.assert_not_called()


def test_on_a_telegram_screen_only_the_whatsapp_menu_items_refuse(monkeypatch):
    """Every menu-bar item, chosen while Telegram is on screen. No menu is built."""
    ids = itertools.count(1000)
    monkeypatch.setattr(wx, "NewIdRef", lambda: next(ids))
    monkeypatch.setattr(wx, "MenuBar", Mock)
    monkeypatch.setattr(wx, "Menu", Mock)
    monkeypatch.setattr(window_chrome, "profile_is_local", lambda _window: True)
    monkeypatch.setattr(window_chrome.pending_install, "has_pending", lambda _window: False)
    monkeypatch.setattr(window_chrome.pending_install, "install_pending", Mock())
    monkeypatch.setattr(shortcut_bindings, "refresh_menu_shortcuts", lambda _window: None)
    win = Mock(account_id="test", registry=Mock(list=lambda: []), i18n=SimpleNamespace(t=lambda key: key),
               telegram_panel=SimpleNamespace(IsShownOnScreen=lambda: True),
               combined_chats_panel=SimpleNamespace(IsShownOnScreen=lambda: False))
    win._add_whatsapp_accounts_item = lambda menu: MainWindow._add_whatsapp_accounts_item(win, menu)
    MainWindow._build_menubar(win)
    names = {value: name for name, value in vars(win).items() if name.startswith("_ID_")}
    names.update({int(item): f"accounts {next(iter(action))}" for item, action in win._accounts_menu_id_map.items()})
    refused, acted = set(), set()
    for (event, handler), item in win.Bind.call_args_list:
        if event is wx.EVT_MENU:
            win.output.reset_mock()
            handler(None)
            said = win.output.call_args == call("whatsapp_only_command", interrupt=True)
            (refused if said else acted).add(names[item["id"]])
    assert refused == {
        "_ID_DISCONNECT", "_ID_RESYNC_ALL", "_ID_RESYNC_CONVERSATION", "_ID_SYNC_MEDIA", "_ID_RECONNECT_NOW",
        "_ID_FORCE_REINSTALL_WPP"}
    # A new menu item has to be put in one of the two groups.
    assert acted == {
        "_ID_MARK_ALL_READ", "_ID_SETTINGS", "_ID_WA_SETTINGS", "_ID_EXPORT_SETTINGS", "_ID_IMPORT_SETTINGS",
        "_ID_EXIT", "_ID_OFFLINE_MENU", "_ID_SHORTCUTS", "_ID_FORCE_UPDATE", "_ID_FORCE_REINSTALL_ZIP",
        "_ID_INSTALL_PENDING", "_ID_WHATS_NEW", "_ID_WHATS_NEW_SINCE", "_ID_ABOUT", "_ID_HELP_GUIDE",
        "_ID_WHATSAPP", "_ID_TELEGRAM", "_ID_COMBINED_CHATS",
        "accounts open_switch", "accounts open_manager", "accounts close_current"}


@pytest.mark.parametrize("screen", SCREENS)
def test_mark_all_read_is_about_the_session_on_screen(screen):
    win = window(screen, chats={"a@s.whatsapp.net": {"unreadCount": 3}}, mark_conversations_as_read=Mock())
    win.settings["user_interface"] = {"confirm_mark_all_read": False}
    MainWindow._on_mark_all_read(win)
    assert win.mark_conversations_as_read.called is (screen == "whatsapp")
    assert win.telegram_panel.mark_all_chats_read.called is (screen == "telegram")
    if screen == "shared":
        win.output.assert_called_once_with("mark_all_read_shared_list", interrupt=True)


WHATSAPP, TELEGRAM, REMOTE = (ChatKey("whatsapp", "test", "a@s.whatsapp.net"), ChatKey("telegram", "test", 9),
                              ChatKey("whatsapp", "other", "b@s.whatsapp.net"))


@pytest.mark.parametrize("key, spoken", [(WHATSAPP, "presence of a"), (TELEGRAM, None),
                                         (REMOTE, "presence_unavailable"), (None, "combined_chats_empty")])
def test_alt_t_in_the_shared_list_is_about_its_selected_row(key, spoken):
    hidden = SimpleNamespace(conversation={"remoteJid": "hidden@s.whatsapp.net"})
    win = window("shared", conversations_panel=hidden, account_id="test")
    win._presence_announcement_for_chat = lambda chat: f"presence of {chat['remoteJid'][0]}"
    telegram = Mock()
    win.combined_chats_panel.selected = lambda: CombinedChat(key, "Anna") if key else None
    win.combined_chats_panel.sources = SimpleNamespace(
        telegram=telegram, telegram_chat=lambda asked: object() if asked == TELEGRAM else None,
        whatsapp_chat=lambda asked: {"remoteJid": asked.chat_id} if asked == WHATSAPP else None)
    MainWindow._on_global_alt_t(win, None)
    if spoken is None:
        telegram._speak_telegram_presence.assert_called_once_with(view="shared_chats")
        win.output.assert_not_called()
    else:
        win.output.assert_called_once_with(spoken)
        telegram._speak_telegram_presence.assert_not_called()


def test_alt_t_on_telegram_is_still_telegrams():
    win = window("telegram", conversations_panel=SimpleNamespace(conversation={"remoteJid": "hidden"}))
    MainWindow._on_global_alt_t(win, None)
    win.telegram_panel.run_navigation_shortcut.assert_called_once_with("main.ID_ALT_T")
    win.output.assert_not_called()
