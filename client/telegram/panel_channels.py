"""A Telegram channel's info window and, for its owner and admins, its edit."""

from __future__ import annotations

from concurrent.futures import Future

import wx

from ui.dialogs.channels import ChannelEditDialog

from .channel_info import (DESCRIPTION_LIMIT, NAME_LIMIT, ChannelSettings, channel_edit_requests,
                           channel_info_lines, channel_settings, chosen_reactions_text, edit_result, settled)
from .models import ChatKey
from .panel_dialogs import Choice, choose, restore_focus, show_profile_text
from .profiles import public_username


def reaction_options(i18n, settings):
    """The dialog's choices of who may react: any emoji, the emoji chosen
    now (only when some are), emoji to choose after OK, or none. Any emoji
    turns paid Star reactions off, and says so when they are on."""
    options = [("all", i18n.t("telegram_channel_reactions_all_unpaid") if settings.paid
                else i18n.t("channels_reactions_all"))]
    if settings.reactions == "some":
        options.append(("keep", chosen_reactions_text(i18n, settings.emojis, settings.custom_emojis,
                                                      settings.paid)))
    options.append(("choose", i18n.t("telegram_channel_reactions_choose")))
    options.append(("none", i18n.t("channels_reactions_none")))
    return tuple(options)


def emoji_choices(active, current):
    """Every emoji Telegram accepts as a reaction, the current ones included."""
    return [Choice(emoji, emoji) for emoji in dict.fromkeys((*active, *current))]


class TelegramChannelsMixin:
    def _show_channel_info(self, key, still_selected):
        service = self._service
        title = self.i18n.t("telegram_channel_info").replace("&", "")
        _, group_id = service.group_reference(key)

        def display(full_info=None, discussion=""):
            chat, group = service.channel_records(key)
            lines = channel_info_lines(self.i18n, chat, group, full_info, username=public_username(group),
                                       discussion=discussion)
            show_profile_text(self, title, lines)

        def details(full_info):
            service.remember_group_member_access(group_id, full_info.get("can_get_members"))
            linked = full_info.get("linked_chat_id")
            if not isinstance(linked, int) or not linked:
                display(full_info)
                return
            known = service.chat_identity(ChatKey("telegram", key.account_id, linked))
            if known is not None:
                display(full_info, known.title)
                return

            def found(chat):
                service.remember_chat(chat)
                display(full_info, str(chat.get("title") or ""))

            self._after_operation(service.request({"@type": "getChat", "chat_id": linked}), found,
                                  valid=still_selected, fallback=lambda: display(full_info))

        if not group_id:
            display()
            return
        future = service.request({"@type": "getSupergroupFullInfo", "supergroup_id": group_id})
        self._after_operation(future, details, valid=still_selected, fallback=display)

    def _edit_channel(self, view):
        service = self._service
        chat = self._chat_in_view(view)
        if service is None or chat is None or not chat.can_edit_channel:
            return
        key = chat.key
        _, group_id = service.group_reference(key)
        if not group_id:
            self._set_status("channel_edit_failed")
            return

        def still_selected():
            return self._group_selection_is(view, key)

        def edit(full_info):
            current = service.chat(key)
            if current is None or not current.can_edit_channel:
                # The rights went away while Telegram answered.
                self._set_status("channel_edit_failed")
                return
            raw, group = service.channel_records(key)
            before = channel_settings(raw, group, full_info)
            after = self._ask_channel_settings(before)
            if after is None or self._service is not service:
                return
            requests = channel_edit_requests(key.chat_id, group_id, before, after, raw.get("available_reactions"))
            if after.reactions is None:
                requests.append(("channels_reactions", None))
            self._send_channel_edit(requests)

        future = service.request({"@type": "getSupergroupFullInfo", "supergroup_id": group_id})
        self._after_operation(future, edit, valid=still_selected,
                              fallback=lambda: self._set_status("telegram_channel_edit_unavailable"))

    def _ask_channel_settings(self, before: ChannelSettings):
        """The settings the user chose, None when cancelled or left without a
        name. Its reactions are None when emoji were to be chosen but Telegram
        gave no list of them."""
        i18n = self.i18n
        options = reaction_options(i18n, before)
        initial = "keep" if before.reactions == "some" else before.reactions
        previous = wx.Window.FindFocus()
        with ChannelEditDialog(self, i18n, i18n.t("channels_edit_title"), before.title, before.description,
                               initial, None, limits=(NAME_LIMIT, DESCRIPTION_LIMIT), reaction_options=options,
                               options=((i18n.t("telegram_channel_sign_messages"), before.sign_messages),
                                        (i18n.t("telegram_channel_show_authors"), before.show_sender))) as dialog:
            sign, authors = dialog.options
            # A signature links to its author only when posts are signed.
            authors.Enable(sign.GetValue())
            sign.Bind(wx.EVT_CHECKBOX, lambda event: authors.Enable(sign.GetValue()))
            accepted = dialog.ShowModal() == wx.ID_OK
            if accepted:
                title, description, reactions, _ = dialog.values()
                sign_messages, show_sender = dialog.option_values()
        restore_focus(previous)
        if not accepted:
            return None
        if not title:
            # Said before any emoji list: nothing would be saved without a name.
            self._set_status("channels_name_required")
            return None
        emojis = before.emojis
        if reactions in ("keep", ""):
            reactions = before.reactions
        elif reactions == "choose":
            reactions, emojis = self._choose_reaction_emojis(before)
        return ChannelSettings(title, description, reactions, emojis, sign_messages, sign_messages and show_sender)

    def _choose_reaction_emojis(self, before):
        """("some", the emoji checked), the settings unchanged when the list is
        cancelled, or (None, ()) when Telegram never listed its reactions."""
        choices = emoji_choices(getattr(self._service, "active_emoji_reactions", ()), before.emojis)
        if not choices:
            return None, ()
        label = self.i18n.t("channels_reactions").replace("&", "")
        picked = choose(self, self.i18n.t("telegram_channel_reactions_title"), label, choices, multiple=True,
                        checked=before.emojis if before.reactions == "some" else ())
        if not picked:
            return before.reactions, before.emojis
        return "some", tuple(picked)

    def _send_channel_edit(self, requests):
        if not requests:
            self._set_status("telegram_channel_unchanged")
            return
        service = self._service
        labels = [label for label, _ in requests]
        futures = []
        for _, payload in requests:
            if payload is None:
                # Nothing could be chosen: said as a change not saved.
                futures.append(Future())
                futures[-1].set_exception(RuntimeError("no reactions to choose from"))
            else:
                futures.append(service.request(payload))

        def report(results):
            status, fields = edit_result(self.i18n, labels, results)
            self._set_status(status, **fields)

        self._after_operation(settled(futures), report)
