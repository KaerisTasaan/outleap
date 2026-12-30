import asyncio
import unittest
import uuid
from unittest.mock import AsyncMock, Mock, patch

from mcp.shared.exceptions import MCPError

from outleap.inventory_mcp import (
    INCOMPLETE_LIST_MESSAGE,
    PASTE_PARTIAL_MESSAGE,
    TOOLS,
    WRITE_TOOLS,
    InventoryMCPServer,
    map_viewer_reply,
)

TOOL_NAMES = [
    "inventory.open_panel",
    "inventory.get_ui_state",
    "inventory.get_root",
    "inventory.get_items_info",
    "inventory.get_direct_descendants",
    "inventory.expand_folder",
    "inventory.collapse_folder",
    "inventory.set_filter",
    "inventory.set_tab",
    "inventory.get_load_state",
    "inventory.set_sort",
    "inventory.select",
    "inventory.add_to_selection",
    "inventory.remove_from_selection",
    "inventory.open_menu",
    "inventory.get_context_actions",
    "inventory.invoke_context_action",
    "inventory.close_menu",
    "inventory.continue_action",
    "inventory.rename",
    "inventory.create_folder",
    "inventory.delete",
    "inventory.copy",
    "inventory.cut",
    "inventory.paste",
    "inventory.paste_link",
    "inventory.protect",
    "inventory.unprotect",
    "inventory.get_permissions",
    "inventory.resolve_link",
    "inventory.get_link_replace_state",
    "inventory.set_link_replace_source",
    "inventory.set_link_replace_target",
    "inventory.set_link_replace_delete_only",
    "inventory.refresh_link_replace",
    "inventory.start_link_replace",
    "inventory.stop_link_replace",
    "session.login",
    "session.login_state",
    "session.wait_ready",
    "session.quit",
    "session.continue_quit",
    "session.set_autorespond",
    "session.set_unavailable",
    "session.set_autorespond_reply",
    "session.set_unavailable_reply",
    "session.get_rlv_saved",
    "session.get_rlv_live",
    "session.set_rlv_saved",
    "notification.list",
    "notification.respond",
]

ITEM_ID = "11111111-1111-1111-1111-111111111111"
FOLDER_ID = "22222222-2222-2222-2222-222222222222"
OBJECT_ID = "33333333-3333-3333-3333-333333333333"
CONTINUATION_ID = "44444444-4444-4444-4444-444444444444"
NOTIFY_ID = "55555555-5555-5555-5555-555555555555"


def _ready_server(leap_timeout=1.0) -> InventoryMCPServer:
    server = InventoryMCPServer("127.0.0.1", 9063, leap_timeout=leap_timeout)
    client = Mock()
    client.connected = True
    server._leap_client = client
    server._inventory = AsyncMock()
    server._login = AsyncMock()
    server._startup = AsyncMock()
    server._app = AsyncMock()
    server._agent = AsyncMock()
    server._notifications = AsyncMock()
    return server


def _tool_cases():
    item = uuid.UUID(ITEM_ID)
    folder = uuid.UUID(FOLDER_ID)
    obj = uuid.UUID(OBJECT_ID)
    continuation = uuid.UUID(CONTINUATION_ID)
    notify = uuid.UUID(NOTIFY_ID)
    return [
        ("inventory.open_panel", {}, "_inventory", "open_panel", (), {}),
        (
            "inventory.get_ui_state",
            {"max_rows": 10, "cursor": "c1"},
            "_inventory",
            "get_ui_state",
            (10, "c1"),
            {},
        ),
        ("inventory.get_root", {}, "_inventory", "get_root", (), {}),
        (
            "inventory.get_items_info",
            {"item_ids": [ITEM_ID]},
            "_inventory",
            "get_user_items_info",
            ([item],),
            {},
        ),
        (
            "inventory.get_direct_descendants",
            {"folder_id": FOLDER_ID, "limit": 5, "cursor": "2"},
            "_inventory",
            "get_user_direct_descendants",
            (folder,),
            {"limit": 5, "cursor": "2"},
        ),
        (
            "inventory.expand_folder",
            {"folder_id": FOLDER_ID},
            "_inventory",
            "expand_folder",
            (folder,),
            {},
        ),
        (
            "inventory.collapse_folder",
            {"folder_id": FOLDER_ID},
            "_inventory",
            "collapse_folder",
            (folder,),
            {},
        ),
        ("inventory.set_filter", {"filter": "hat"}, "_inventory", "set_filter", ("hat",), {}),
        ("inventory.set_tab", {"tab": "Recent"}, "_inventory", "set_tab", ("Recent",), {}),
        (
            "inventory.get_load_state",
            {"folder_id": FOLDER_ID, "item_id": ITEM_ID},
            "_inventory",
            "get_load_state",
            (),
            {"folder_id": folder, "item_id": item},
        ),
        (
            "inventory.set_sort",
            {"sort_by": "date", "folders_always_by_name": True, "system_folders_to_top": False},
            "_inventory",
            "set_sort",
            (),
            {
                "sort_by": "date",
                "folders_always_by_name": True,
                "system_folders_to_top": False,
            },
        ),
        (
            "inventory.select",
            {"object_ids": [OBJECT_ID]},
            "_inventory",
            "select_objects",
            ([obj],),
            {},
        ),
        (
            "inventory.add_to_selection",
            {"object_ids": [OBJECT_ID]},
            "_inventory",
            "add_to_selection",
            ([obj],),
            {},
        ),
        (
            "inventory.remove_from_selection",
            {"object_ids": [OBJECT_ID]},
            "_inventory",
            "remove_from_selection",
            ([obj],),
            {},
        ),
        ("inventory.open_menu", {"menu": "gear"}, "_inventory", "open_menu", ("gear",), {}),
        (
            "inventory.get_context_actions",
            {"menu_token": "tok"},
            "_inventory",
            "get_context_actions",
            ("tok",),
            {},
        ),
        (
            "inventory.invoke_context_action",
            {"menu_token": "tok", "action_id": "Copy", "arguments": {"accept": True}},
            "_inventory",
            "invoke_context_action",
            ("tok", "Copy", {"accept": True}),
            {},
        ),
        ("inventory.close_menu", {"menu_token": "tok"}, "_inventory", "close_menu", ("tok",), {}),
        (
            "inventory.continue_action",
            {"continuation_id": CONTINUATION_ID, "arguments": {"accept": True}},
            "_inventory",
            "continue_action",
            (continuation, {"accept": True}),
            {},
        ),
        (
            "inventory.rename",
            {"object_id": OBJECT_ID, "name": "Box", "arguments": {"accept": True}},
            "_inventory",
            "rename_object",
            (obj, "Box", {"accept": True}),
            {},
        ),
        (
            "inventory.create_folder",
            {"name": "Box", "folder_id": FOLDER_ID},
            "_inventory",
            "create_folder",
            ("Box", folder),
            {},
        ),
        (
            "inventory.delete",
            {"arguments": {"accept": True}},
            "_inventory",
            "delete_selection",
            ({"accept": True},),
            {},
        ),
        ("inventory.copy", {}, "_inventory", "copy_selection", (), {}),
        (
            "inventory.cut",
            {"arguments": {"accept": False}},
            "_inventory",
            "cut_selection",
            ({"accept": False},),
            {},
        ),
        (
            "inventory.paste",
            {"folder_id": FOLDER_ID, "arguments": {"accept": True}},
            "_inventory",
            "paste_into",
            (folder, {"accept": True}),
            {},
        ),
        (
            "inventory.paste_link",
            {"folder_id": FOLDER_ID},
            "_inventory",
            "paste_link_into",
            (folder, None),
            {},
        ),
        (
            "inventory.protect",
            {"folder_id": FOLDER_ID},
            "_inventory",
            "protect_folder",
            (folder, None),
            {},
        ),
        (
            "inventory.unprotect",
            {"folder_id": FOLDER_ID},
            "_inventory",
            "unprotect_folder",
            (folder, None),
            {},
        ),
        (
            "inventory.get_permissions",
            {"object_id": OBJECT_ID},
            "_inventory",
            "get_permissions",
            (obj,),
            {},
        ),
        (
            "inventory.resolve_link",
            {"object_id": OBJECT_ID},
            "_inventory",
            "resolve_link",
            (obj,),
            {},
        ),
        ("inventory.get_link_replace_state", {}, "_inventory", "get_link_replace_state", (), {}),
        (
            "inventory.set_link_replace_source",
            {"item_id": ITEM_ID},
            "_inventory",
            "set_link_replace_source",
            (item,),
            {},
        ),
        (
            "inventory.set_link_replace_target",
            {"item_id": ITEM_ID},
            "_inventory",
            "set_link_replace_target",
            (item,),
            {},
        ),
        (
            "inventory.set_link_replace_delete_only",
            {"enabled": True},
            "_inventory",
            "set_link_replace_delete_only",
            (True,),
            {},
        ),
        ("inventory.refresh_link_replace", {}, "_inventory", "refresh_link_replace", (), {}),
        ("inventory.start_link_replace", {}, "_inventory", "start_link_replace", (), {}),
        ("inventory.stop_link_replace", {}, "_inventory", "stop_link_replace", (), {}),
        ("session.login", {}, "_login", "commit_login", (), {}),
        ("session.login_state", {}, "_startup", "get_startup_state", (), {}),
        (
            "session.wait_ready",
            {"timeout_seconds": 5},
            "_startup",
            "wait_ready",
            (5.0,),
            {},
        ),
        ("session.quit", {}, "_app", "user_quit", (), {}),
        (
            "session.continue_quit",
            {"continuation_id": CONTINUATION_ID},
            "_app",
            "continue_quit",
            (continuation, None),
            {},
        ),
        (
            "session.set_autorespond",
            {"enabled": True},
            "_agent",
            "set_autorespond",
            (True,),
            {},
        ),
        (
            "session.set_unavailable",
            {"enabled": False},
            "_agent",
            "set_unavailable",
            (False,),
            {},
        ),
        (
            "session.set_autorespond_reply",
            {"message": "away"},
            "_agent",
            "set_autorespond_reply",
            ("away",),
            {},
        ),
        (
            "session.set_unavailable_reply",
            {"message": "busy"},
            "_agent",
            "set_unavailable_reply",
            ("busy",),
            {},
        ),
        ("session.get_rlv_saved", {}, "_agent", "get_rlv_saved", (), {}),
        ("session.get_rlv_live", {}, "_agent", "get_rlv_live", (), {}),
        (
            "session.set_rlv_saved",
            {"enabled": True},
            "_agent",
            "set_rlv_saved",
            (True,),
            {},
        ),
        (
            "notification.list",
            {"channel": "Visible"},
            "_notifications",
            "list_channel_notifications",
            ("Visible",),
            {},
        ),
        (
            "notification.respond",
            {"uuid": NOTIFY_ID, "response": {"Yes": True}},
            "_notifications",
            "respond_with_reply",
            (notify, {"Yes": True}),
            {},
        ),
    ]


class TestInventoryMCP(unittest.IsolatedAsyncioTestCase):
    def test_tool_table_lists_the_51_names(self):
        self.assertEqual(TOOL_NAMES, list(TOOLS))
        self.assertEqual(51, len(TOOLS))
        self.assertNotIn("session.apply_defaults", TOOLS)
        self.assertNotIn("inventory.select_object", TOOLS)
        self.assertNotIn("inventory.enter_single_folder", TOOLS)
        self.assertNotIn("inventory.leave_single_folder", TOOLS)
        self.assertNotIn("inventory.set_view_mode", TOOLS)

    def test_write_tools_are_the_mutating_names(self):
        self.assertEqual(
            {
                "inventory.open_panel",
                "inventory.expand_folder",
                "inventory.collapse_folder",
                "inventory.set_filter",
                "inventory.set_tab",
                "inventory.set_sort",
                "inventory.select",
                "inventory.add_to_selection",
                "inventory.remove_from_selection",
                "inventory.open_menu",
                "inventory.invoke_context_action",
                "inventory.close_menu",
                "inventory.continue_action",
                "inventory.rename",
                "inventory.create_folder",
                "inventory.delete",
                "inventory.copy",
                "inventory.cut",
                "inventory.paste",
                "inventory.paste_link",
                "inventory.protect",
                "inventory.unprotect",
                "session.login",
                "session.quit",
                "session.continue_quit",
                "session.set_autorespond",
                "session.set_unavailable",
                "session.set_autorespond_reply",
                "session.set_unavailable_reply",
                "session.set_rlv_saved",
                "inventory.set_link_replace_source",
                "inventory.set_link_replace_target",
                "inventory.set_link_replace_delete_only",
                "inventory.refresh_link_replace",
                "inventory.start_link_replace",
                "inventory.stop_link_replace",
                "notification.respond",
            },
            WRITE_TOOLS,
        )

    def test_construct_does_not_start_mcp_or_leap(self):
        server = InventoryMCPServer("127.0.0.1", 9063)
        self.assertIsNone(server.mcp_server)
        self.assertIsNone(server.bound_port)
        self.assertEqual(False, server.listening.is_set())

    def test_map_viewer_reply_keeps_each_result_word(self):
        for status in (
            "completed",
            "completed_partial",
            "incomplete",
            "dispatched",
            "rejected",
            "awaiting_input",
            "unsupported",
            "stale",
        ):
            mapped = map_viewer_reply({"result": status})
            self.assertEqual(status, mapped["result"])

    def test_login_state_description_names_disconnected(self):
        description = TOOLS["session.login_state"]["description"]
        self.assertIn("disconnected", description)
        self.assertNotIn("this call returns rejected", description)

    def test_disallowed_tool_descriptions_name_disconnect_reject(self):
        for name in (
            "inventory.get_root",
            "session.wait_ready",
            "session.get_rlv_live",
            "session.set_autorespond",
        ):
            with self.subTest(name=name):
                self.assertIn("viewer is disconnected", TOOLS[name]["description"])
                self.assertIn("disconnected true", TOOLS[name]["description"])

    def test_allowed_tool_descriptions_omit_disconnect_reject(self):
        for name in (
            "session.get_rlv_saved",
            "notification.list",
            "notification.respond",
            "session.quit",
            "session.continue_quit",
        ):
            with self.subTest(name=name):
                self.assertNotIn("viewer is disconnected", TOOLS[name]["description"])

    def test_login_description_omits_disconnect_reject(self):
        description = TOOLS["session.login"]["description"]
        self.assertNotIn("viewer is disconnected", description)
        self.assertIn("this call gets no reply", description)

    def test_map_viewer_reply_adds_inspect_messages(self):
        paste = map_viewer_reply({"result": "completed_partial", "folder_id": "a"})
        self.assertEqual(PASTE_PARTIAL_MESSAGE, paste["message"])
        rename = map_viewer_reply({"result": "completed_partial", "next_step": "rename"})
        self.assertEqual({"result": "completed_partial", "next_step": "rename"}, rename)
        incomplete = map_viewer_reply({"result": "incomplete", "items": []})
        self.assertEqual(INCOMPLETE_LIST_MESSAGE, incomplete["message"])

    async def test_each_tool_calls_one_wrapper(self):
        cases = _tool_cases()
        self.assertEqual(TOOL_NAMES, [case[0] for case in cases])
        for name, args, owner, method, call_args, call_kwargs in cases:
            with self.subTest(name=name):
                server = _ready_server()
                reply = {"result": "completed", "tool": name}
                getattr(getattr(server, owner), method).return_value = reply
                result = await server.invoke_tool(name, args)
                self.assertEqual(reply, result.structured_content)
                self.assertEqual(False, result.is_error)
                getattr(getattr(server, owner), method).assert_awaited_once_with(*call_args, **call_kwargs)

    async def test_unknown_tool_raises_invalid_params(self):
        server = _ready_server()
        with self.assertRaises(MCPError) as raised:
            await server.invoke_tool("inventory.enter_single_folder", {})
        self.assertEqual(-32602, raised.exception.code)
        self.assertEqual("Unknown tool: inventory.enter_single_folder", raised.exception.message)
        server._inventory.get_ui_state.assert_not_called()

    async def test_tool_without_leap_fails_at_once(self):
        server = InventoryMCPServer("127.0.0.1", 9063)
        result = await server.invoke_tool("inventory.get_ui_state", {})
        self.assertEqual(True, result.is_error)
        self.assertEqual("LEAP is unavailable", result.content[0].text)

    async def test_paste_partial_includes_inspect_message(self):
        server = _ready_server()
        server._inventory.paste_into.return_value = {
            "result": "completed_partial",
            "folder_id": FOLDER_ID,
        }
        result = await server.invoke_tool("inventory.paste", {"folder_id": FOLDER_ID})
        self.assertEqual("completed_partial", result.structured_content["result"])
        self.assertEqual(PASTE_PARTIAL_MESSAGE, result.structured_content["message"])

    async def test_incomplete_list_includes_load_state_message(self):
        server = _ready_server()
        server._inventory.get_user_direct_descendants.return_value = {
            "result": "incomplete",
            "categories": [],
            "items": [],
        }
        result = await server.invoke_tool("inventory.get_direct_descendants", {"folder_id": FOLDER_ID})
        self.assertEqual("incomplete", result.structured_content["result"])
        self.assertEqual(INCOMPLETE_LIST_MESSAGE, result.structured_content["message"])

    async def test_write_timeout_is_unknown_and_not_retried(self):
        server = _ready_server()
        server._inventory.delete_selection.side_effect = asyncio.TimeoutError
        result = await server.invoke_tool("inventory.delete", {})
        self.assertEqual(True, result.is_error)
        self.assertEqual("unknown outcome", result.content[0].text)
        self.assertEqual(1, server._inventory.delete_selection.await_count)

    async def test_read_timeout_has_message(self):
        server = _ready_server()
        server._inventory.get_root.side_effect = asyncio.TimeoutError
        result = await server.invoke_tool("inventory.get_root", {})
        self.assertEqual(True, result.is_error)
        self.assertEqual("LEAP request timed out", result.content[0].text)
        self.assertEqual(1, server._inventory.get_root.await_count)

    async def test_read_disconnect_is_leap_unavailable(self):
        server = _ready_server()
        started = asyncio.Event()
        reply = asyncio.get_running_loop().create_future()

        async def hang(*_args, **_kwargs):
            started.set()
            return await reply

        server._inventory.get_root.side_effect = hang
        task = asyncio.create_task(server.invoke_tool("inventory.get_root", {}))
        await started.wait()
        reply.cancel()
        result = await task
        self.assertEqual(True, result.is_error)
        self.assertEqual("LEAP is unavailable", result.content[0].text)

    async def test_write_disconnect_is_unknown(self):
        server = _ready_server()
        started = asyncio.Event()
        reply = asyncio.get_running_loop().create_future()

        async def hang(*_args, **_kwargs):
            started.set()
            return await reply

        server._inventory.delete_selection.side_effect = hang
        task = asyncio.create_task(server.invoke_tool("inventory.delete", {}))
        await started.wait()
        reply.cancel()
        result = await task
        self.assertEqual(True, result.is_error)
        self.assertEqual("unknown outcome", result.content[0].text)

    async def test_cancel_during_read_raises(self):
        server = _ready_server()
        started = asyncio.Event()

        async def hang(*_args, **_kwargs):
            started.set()
            await asyncio.get_running_loop().create_future()

        server._inventory.get_root.side_effect = hang
        task = asyncio.create_task(server.invoke_tool("inventory.get_root", {}))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_cancel_after_write_raises(self):
        server = _ready_server()
        started = asyncio.Event()

        async def hang(*_args, **_kwargs):
            started.set()
            await asyncio.get_running_loop().create_future()

        server._inventory.delete_selection.side_effect = hang
        task = asyncio.create_task(server.invoke_tool("inventory.delete", {}))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_viewer_error_sets_is_error(self):
        server = _ready_server()
        server._inventory.get_ui_state.return_value = {"error": "unavailable"}
        result = await server.invoke_tool("inventory.get_ui_state", {})
        self.assertEqual(True, result.is_error)
        self.assertEqual("unavailable", result.structured_content["error"])

    async def test_notification_respond_refuses_inventory_prompt(self):
        server = _ready_server()
        server._inventory.delete_selection.return_value = {
            "result": "awaiting_input",
            "continuation_id": CONTINUATION_ID,
            "prompt": "Delete selected items?",
        }
        first = await server.invoke_tool("inventory.delete", {})
        self.assertEqual("awaiting_input", first.structured_content["result"])
        refused = await server.invoke_tool(
            "notification.respond",
            {"uuid": CONTINUATION_ID, "response": {"ok": True}},
        )
        self.assertEqual("rejected", refused.structured_content["result"])
        self.assertEqual("prompt owned by inventory", refused.structured_content["reason"])
        server._notifications.respond_with_reply.assert_not_called()

    async def test_owned_prompt_matches_uuid_without_hyphens(self):
        server = _ready_server()
        server._inventory.delete_selection.return_value = {
            "result": "awaiting_input",
            "continuation_id": CONTINUATION_ID,
            "prompt": "Delete selected items?",
        }
        await server.invoke_tool("inventory.delete", {})
        refused = await server.invoke_tool(
            "notification.respond",
            {"uuid": CONTINUATION_ID.replace("-", ""), "response": {"ok": True}},
        )
        self.assertEqual("rejected", refused.structured_content["result"])
        self.assertEqual("prompt owned by inventory", refused.structured_content["reason"])

    async def test_continue_clears_owned_prompt(self):
        server = _ready_server()
        server._inventory.delete_selection.return_value = {
            "result": "awaiting_input",
            "continuation_id": CONTINUATION_ID,
            "notification_uuid": NOTIFY_ID,
            "prompt": "Delete selected items?",
        }
        first = await server.invoke_tool("inventory.delete", {})
        self.assertEqual("awaiting_input", first.structured_content["result"])
        server._inventory.continue_action.return_value = {"result": "completed"}
        second = await server.invoke_tool(
            "inventory.continue_action",
            {"continuation_id": CONTINUATION_ID, "arguments": {"accept": True}},
        )
        self.assertEqual("completed", second.structured_content["result"])
        server._notifications.respond_with_reply.return_value = {
            "result": "stale",
            "reason": "notification is not open",
        }
        third = await server.invoke_tool(
            "notification.respond",
            {"uuid": NOTIFY_ID, "response": {"Yes": True}},
        )
        self.assertEqual("stale", third.structured_content["result"])

    async def test_notification_respond_refuses_quit_prompt(self):
        server = _ready_server()
        server._app.user_quit.return_value = {
            "result": "awaiting_input",
            "continuation_id": CONTINUATION_ID,
            "prompt": "Quit?",
        }
        first = await server.invoke_tool("session.quit", {})
        self.assertEqual("awaiting_input", first.structured_content["result"])
        refused = await server.invoke_tool(
            "notification.respond",
            {"uuid": CONTINUATION_ID, "response": {"Quit": True}},
        )
        self.assertEqual("rejected", refused.structured_content["result"])
        self.assertEqual("prompt owned by quit", refused.structured_content["reason"])
        server._notifications.respond_with_reply.assert_not_called()

    async def test_continue_quit_mismatch_keeps_owned_prompt(self):
        server = _ready_server()
        server._app.user_quit.return_value = {
            "result": "awaiting_input",
            "continuation_id": CONTINUATION_ID,
        }
        await server.invoke_tool("session.quit", {})
        server._app.continue_quit.return_value = {
            "result": "rejected",
            "reason": "continuation does not match",
        }
        mismatch = await server.invoke_tool(
            "session.continue_quit",
            {"continuation_id": "66666666-6666-6666-6666-666666666666"},
        )
        self.assertEqual("rejected", mismatch.structured_content["result"])
        refused = await server.invoke_tool(
            "notification.respond",
            {"uuid": CONTINUATION_ID, "response": {"Quit": True}},
        )
        self.assertEqual("prompt owned by quit", refused.structured_content["reason"])

    async def test_disconnected_reject_passes_through(self):
        server = _ready_server()
        reply = {
            "result": "rejected",
            "reason": "viewer is disconnected",
            "disconnected": True,
        }
        server._inventory.get_root.return_value = reply
        result = await server.invoke_tool("inventory.get_root", {})
        self.assertEqual(reply, result.structured_content)
        self.assertEqual(False, result.is_error)

        server._startup.get_startup_state.return_value = {
            "result": "completed",
            "startup_state": "STATE_STARTED",
            "disconnected": True,
        }
        state = await server.invoke_tool("session.login_state", {})
        self.assertEqual(True, state.structured_content["disconnected"])
        self.assertEqual("STATE_STARTED", state.structured_content["startup_state"])

    async def test_wait_ready_rejects_bad_timeout(self):
        server = _ready_server()
        result = await server.invoke_tool("session.wait_ready", {"timeout_seconds": 0})
        self.assertEqual(True, result.is_error)
        self.assertEqual(
            "timeout_seconds must be greater than 0 and at most 300",
            result.content[0].text,
        )
        server._startup.wait_ready.assert_not_called()

    def _writer(self):
        writer = Mock()
        writer.close = Mock()
        writer.wait_closed = AsyncMock()
        return writer

    async def test_second_leap_client_is_dropped(self):
        server = InventoryMCPServer("127.0.0.1", 9063)
        server._slot_held = True
        writer = self._writer()
        with patch("outleap.inventory_mcp.LEAPClient") as leap_client:
            await server._accept_leap(Mock(), writer)
        leap_client.assert_not_called()
        writer.close.assert_called_once_with()
        writer.wait_closed.assert_awaited_once_with()
        self.assertEqual(True, server._slot_held)
        self.assertIsNone(server._leap_client)

    async def test_failed_handshake_leaves_slot_free(self):
        server = InventoryMCPServer("127.0.0.1", 9063)
        writer = self._writer()
        client = Mock()
        client.connect = AsyncMock(side_effect=RuntimeError("bad welcome"))
        with patch("outleap.inventory_mcp.LEAPClient", return_value=client):
            await server._accept_leap(Mock(), writer)
        client.disconnect.assert_called_once_with()
        writer.close.assert_called_once_with()
        self.assertEqual(False, server._slot_held)
        self.assertIsNone(server._leap_client)

    async def test_handshake_installs_one_session(self):
        server = InventoryMCPServer("127.0.0.1", 9063)
        writer = self._writer()
        client = Mock()
        client.connected = True
        client.connect = AsyncMock()
        client.shutdown_event = asyncio.Event()
        with patch("outleap.inventory_mcp.LEAPClient", return_value=client):
            await server._accept_leap(Mock(), writer)
        self.assertEqual(True, server._slot_held)
        self.assertIs(client, server._leap_client)
        client.shutdown_event.set()
        await server._session_watch
        self.assertEqual(False, server._slot_held)
        self.assertIsNone(server._leap_client)
