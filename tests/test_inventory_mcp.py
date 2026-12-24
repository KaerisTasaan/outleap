import asyncio
import functools
import unittest
import uuid

import llsd
from llsd.serde_notation import LLSDNotationFormatter

try:
    from mcp import Client
    from mcp.shared.exceptions import MCPError
except ImportError:
    Client = None
    MCPError = Exception

from outleap.inventory_mcp import (
    INCOMPLETE_LIST_MESSAGE,
    PASTE_PARTIAL_MESSAGE,
    TOOLS,
    WRITE_TOOLS,
    InventoryMCPServer,
)

FORMATTER = LLSDNotationFormatter()


def _leap_frame(pump, data) -> bytes:
    payload = FORMATTER.format({"pump": pump, "data": data})
    return str(len(payload)).encode("utf-8") + b":" + payload


async def _read_leap(reader: asyncio.StreamReader):
    length = int((await reader.readuntil(b":"))[:-1].decode("utf-8"))
    payload = await reader.readexactly(length)
    return llsd.parse_notation(payload)


class FakeViewer:
    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.reader = None
        self.writer = None
        self.commands = []

    async def connect(self) -> None:
        self.reader, self.writer = await asyncio.open_connection(self.host, self.port)
        self.writer.write(
            _leap_frame(
                "reply_pump",
                {"command": "cmd_pump", "process_id": 1, "args": []},
            )
        )
        await self.writer.drain()

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:
                pass
            self.writer = None

    async def reply_next(self, extra=None) -> dict:
        message = await asyncio.wait_for(_read_leap(self.reader), timeout=2)
        self.commands.append(message)
        data = dict(extra or {})
        data["reqid"] = message["data"]["reqid"]
        self.writer.write(_leap_frame("reply_pump", data))
        await self.writer.drain()
        return message


def _with_client(fn):
    @functools.wraps(fn)
    async def wrapper(self):
        self.server = InventoryMCPServer("127.0.0.1", 0, leap_timeout=2)
        self.viewer = None
        async with Client(self.server.mcp_server) as self.client:
            await asyncio.wait_for(self.server.listening.wait(), timeout=2)
            try:
                await fn(self)
            finally:
                if self.viewer is not None:
                    await self.viewer.close()

    return wrapper


@unittest.skipIf(Client is None, "mcp extra requires Python 3.11")
class TestInventoryMCP(unittest.IsolatedAsyncioTestCase):

    async def _connect_viewer(self) -> FakeViewer:
        viewer = FakeViewer("127.0.0.1", self.server.bound_port)
        await viewer.connect()
        for _ in range(50):
            if self.server._leap_client is not None:
                break
            await asyncio.sleep(0.02)
        self.assertIsNotNone(self.server._leap_client)
        self.viewer = viewer
        return viewer

    async def test_initialize_and_tools(self):
        tools = await self.client.list_tools()
        names = [tool.name for tool in tools.tools]
        self.assertEqual(list(TOOLS), names)
        self.assertEqual(51, len(names))
        self.assertNotIn("session.apply_defaults", names)
        self.assertNotIn("inventory.select_object", names)
        self.assertNotIn("inventory.enter_single_folder", names)
        self.assertNotIn("inventory.leave_single_folder", names)
        self.assertNotIn("inventory.set_view_mode", names)
        for required in (
            "inventory.get_root",
            "inventory.set_tab",
            "inventory.get_load_state",
            "inventory.open_menu",
            "inventory.close_menu",
            "inventory.copy",
            "inventory.cut",
            "inventory.paste",
            "inventory.paste_link",
            "inventory.protect",
            "inventory.unprotect",
            "inventory.get_permissions",
            "session.continue_quit",
            "session.set_autorespond",
            "session.set_unavailable",
            "session.set_autorespond_reply",
            "session.set_unavailable_reply",
            "session.get_rlv_saved",
            "session.get_rlv_live",
            "session.set_rlv_saved",
            "inventory.get_link_replace_state",
            "inventory.set_link_replace_source",
            "inventory.set_link_replace_target",
            "inventory.set_link_replace_delete_only",
            "inventory.refresh_link_replace",
            "inventory.start_link_replace",
            "inventory.stop_link_replace",
        ):
            self.assertIn(required, names)

    async def test_tool_without_leap_fails_at_once(self):
        result = await self.client.call_tool("inventory.get_ui_state", {})
        self.assertTrue(result.is_error)
        self.assertIn("LEAP is unavailable", result.content[0].text)

    async def test_tool_returns_viewer_reply(self):
        viewer = await self._connect_viewer()
        reply_task = asyncio.create_task(viewer.reply_next({"result": "completed", "rows": []}))
        result = await self.client.call_tool("inventory.get_ui_state", {"max_rows": 10})
        command = await reply_task
        self.assertEqual("LLInventory", command["pump"])
        self.assertEqual("getUIState", command["data"]["op"])
        self.assertEqual("completed", result.structured_content["result"])

    async def test_viewer_relaunch(self):
        viewer = await self._connect_viewer()
        await viewer.close()
        for _ in range(50):
            if self.server._leap_client is None:
                break
            await asyncio.sleep(0.02)
        self.assertIsNone(self.server._leap_client)
        self.viewer = None

        viewer = await self._connect_viewer()
        reply_task = asyncio.create_task(viewer.reply_next({"str": "STATE_LOGIN_WAIT", "enum": 4}))
        result = await self.client.call_tool("session.login_state", {})
        command = await reply_task
        self.assertEqual("getStartupState", command["data"]["op"])
        self.assertEqual("STATE_LOGIN_WAIT", result.structured_content["str"])

    async def test_mcp_replace_drops_second_client(self):
        first = await self._connect_viewer()
        second = FakeViewer("127.0.0.1", self.server.bound_port)
        await second.connect()
        await asyncio.sleep(0.05)
        self.assertTrue(second.reader.at_eof() or second.writer.is_closing())
        await second.close()

        reply_task = asyncio.create_task(first.reply_next({"result": "completed"}))
        result = await self.client.call_tool("inventory.open_panel", {})
        command = await reply_task
        self.assertEqual("openPanel", command["data"]["op"])
        self.assertEqual("completed", result.structured_content["result"])

    async def test_dropped_tool_is_unknown(self):
        viewer = await self._connect_viewer()
        with self.assertRaises(MCPError) as raised:
            await self.client.call_tool("inventory.enter_single_folder", {})
        self.assertEqual(-32602, raised.exception.code)
        self.assertIn("Unknown tool", raised.exception.message)
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(_read_leap(viewer.reader), timeout=0.3)

    async def test_viewer_results_stay_distinct(self):
        viewer = await self._connect_viewer()
        statuses = [
            "completed",
            "completed_partial",
            "incomplete",
            "dispatched",
            "rejected",
            "awaiting_input",
            "unsupported",
            "stale",
        ]
        for status in statuses:
            reply_task = asyncio.create_task(viewer.reply_next({"result": status}))
            result = await self.client.call_tool("inventory.get_ui_state", {})
            await reply_task
            self.assertEqual(status, result.structured_content["result"])
            self.assertFalse(result.is_error)

    async def test_paste_partial_includes_inspect_message(self):
        viewer = await self._connect_viewer()
        folder_id = str(uuid.uuid4())
        reply_task = asyncio.create_task(
            viewer.reply_next({"result": "completed_partial", "folder_id": folder_id})
        )
        result = await self.client.call_tool("inventory.paste", {"folder_id": folder_id})
        command = await reply_task
        self.assertEqual("pasteInto", command["data"]["op"])
        self.assertEqual("completed_partial", result.structured_content["result"])
        self.assertEqual(PASTE_PARTIAL_MESSAGE, result.structured_content["message"])

    async def test_incomplete_list_includes_load_state_message(self):
        viewer = await self._connect_viewer()
        folder_id = str(uuid.uuid4())
        reply_task = asyncio.create_task(
            viewer.reply_next({"result": "incomplete", "categories": [], "items": []})
        )
        result = await self.client.call_tool("inventory.get_direct_descendants", {"folder_id": folder_id})
        command = await reply_task
        self.assertEqual("getUserDirectDescendants", command["data"]["op"])
        self.assertEqual("incomplete", result.structured_content["result"])
        self.assertEqual(INCOMPLETE_LIST_MESSAGE, result.structured_content["message"])

    async def test_write_timeout_is_unknown_and_not_retried(self):
        viewer = await self._connect_viewer()
        call_task = asyncio.create_task(self.client.call_tool("inventory.delete", {}))
        first = await asyncio.wait_for(_read_leap(viewer.reader), timeout=2)
        self.assertEqual("deleteSelection", first["data"]["op"])
        result = await asyncio.wait_for(call_task, timeout=4)
        self.assertTrue(result.is_error)
        self.assertIn("unknown outcome", result.content[0].text)
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(_read_leap(viewer.reader), timeout=0.3)
        self.assertIn("inventory.delete", WRITE_TOOLS)

    async def test_notification_respond_refuses_inventory_prompt(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        reply_task = asyncio.create_task(
            viewer.reply_next(
                {
                    "result": "awaiting_input",
                    "continuation_id": continuation,
                    "prompt": "Delete selected items?",
                }
            )
        )
        first = await self.client.call_tool("inventory.delete", {})
        await reply_task
        self.assertEqual("awaiting_input", first.structured_content["result"])
        refused = await self.client.call_tool(
            "notification.respond",
            {"uuid": continuation, "response": {"ok": True}},
        )
        self.assertEqual("rejected", refused.structured_content["result"])
        self.assertIn("inventory", refused.structured_content["reason"])
        self.assertEqual(["deleteSelection"], [item["data"]["op"] for item in viewer.commands])
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(_read_leap(viewer.reader), timeout=0.3)

    async def test_wait_ready_is_one_viewer_wait(self):
        viewer = await self._connect_viewer()
        reply_task = asyncio.create_task(viewer.reply_next({"result": "completed", "state": "STATE_STARTED"}))
        result = await self.client.call_tool("session.wait_ready", {"timeout_seconds": 5})
        command = await reply_task
        self.assertEqual("waitReady", command["data"]["op"])
        self.assertEqual(5, command["data"]["timeout_seconds"])
        self.assertEqual("STATE_STARTED", result.structured_content["state"])
        self.assertEqual(1, len(viewer.commands))

    async def test_login_commits_live_button(self):
        viewer = await self._connect_viewer()
        reply_task = asyncio.create_task(viewer.reply_next({"result": "completed"}))
        result = await self.client.call_tool("session.login", {})
        command = await reply_task
        self.assertEqual("LLPanelLogin", command["pump"])
        self.assertEqual("commitLogin", command["data"]["op"])
        self.assertEqual("completed", result.structured_content["result"])

    async def test_probe_does_not_take_leap_slot(self):
        probe_reader, probe_writer = await asyncio.open_connection("127.0.0.1", self.server.bound_port)
        probe_writer.write(b"HEAD / HTTP/1.1\r\n\r\n")
        await probe_writer.drain()
        viewer = await self._connect_viewer()
        reply_task = asyncio.create_task(viewer.reply_next({"result": "completed"}))
        result = await self.client.call_tool("inventory.open_panel", {})
        command = await reply_task
        self.assertEqual("openPanel", command["data"]["op"])
        self.assertEqual("completed", result.structured_content["result"])
        probe_writer.close()
        try:
            await probe_writer.wait_closed()
        except Exception:
            pass
        self.assertIsNotNone(probe_reader)

    async def test_read_timeout_has_message(self):
        viewer = await self._connect_viewer()
        self.server._leap_timeout = 0.2
        call_task = asyncio.create_task(self.client.call_tool("inventory.get_root", {}))
        await asyncio.wait_for(_read_leap(viewer.reader), timeout=2)
        result = await asyncio.wait_for(call_task, timeout=2)
        self.assertTrue(result.is_error)
        self.assertEqual("LEAP request timed out", result.content[0].text)

    async def test_viewer_error_sets_is_error(self):
        viewer = await self._connect_viewer()
        reply_task = asyncio.create_task(viewer.reply_next({"error": "unavailable"}))
        result = await self.client.call_tool("inventory.get_ui_state", {})
        await reply_task
        self.assertTrue(result.is_error)
        self.assertEqual("unavailable", result.structured_content["error"])

    async def test_owned_prompt_matches_uuid_without_hyphens(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        reply_task = asyncio.create_task(
            viewer.reply_next(
                {
                    "result": "awaiting_input",
                    "continuation_id": continuation,
                    "prompt": "Delete selected items?",
                }
            )
        )
        first = await self.client.call_tool("inventory.delete", {})
        await reply_task
        self.assertEqual("awaiting_input", first.structured_content["result"])
        refused = await self.client.call_tool(
            "notification.respond",
            {"uuid": continuation.replace("-", ""), "response": {"ok": True}},
        )
        self.assertEqual("rejected", refused.structured_content["result"])
        self.assertIn("inventory", refused.structured_content["reason"])

    async def test_continue_clears_owned_prompt(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        notification = str(uuid.uuid4())
        reply_task = asyncio.create_task(
            viewer.reply_next(
                {
                    "result": "awaiting_input",
                    "continuation_id": continuation,
                    "notification_uuid": notification,
                    "prompt": "Delete selected items?",
                }
            )
        )
        first = await self.client.call_tool("inventory.delete", {})
        await reply_task
        self.assertEqual("awaiting_input", first.structured_content["result"])
        reply_task = asyncio.create_task(viewer.reply_next({"result": "completed"}))
        second = await self.client.call_tool(
            "inventory.continue_action",
            {"continuation_id": continuation, "arguments": {"accept": True}},
        )
        await reply_task
        self.assertEqual("completed", second.structured_content["result"])
        reply_task = asyncio.create_task(
            viewer.reply_next({"result": "stale", "reason": "notification is not open"})
        )
        third = await self.client.call_tool(
            "notification.respond",
            {"uuid": notification, "response": {"Yes": True}},
        )
        await reply_task
        self.assertEqual("stale", third.structured_content["result"])


for _name, _value in list(TestInventoryMCP.__dict__.items()):
    if _name.startswith("test_"):
        setattr(TestInventoryMCP, _name, _with_client(_value))
