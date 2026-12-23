import asyncio
import io
import json
import unittest
import uuid

import llsd
from llsd.serde_notation import LLSDNotationFormatter

from outleap.inventory_mcp import (
    INCOMPLETE_LIST_MESSAGE,
    MCP_FRAME_LIMIT,
    PASTE_PARTIAL_MESSAGE,
    TOOLS,
    InventoryMCPServer,
    WRITE_TOOLS,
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


class StdoutSink:
    def __init__(self):
        self._chunks = []
        self.lines = asyncio.Queue()
        self._buf = ""

    def write(self, text: str) -> int:
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line:
                self.lines.put_nowait(json.loads(line))
        return len(text)

    def flush(self) -> None:
        return None


class TestInventoryMCP(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.stdin = asyncio.StreamReader()
        self.stdout = StdoutSink()
        self.server = InventoryMCPServer("127.0.0.1", 0, stdin=self.stdin, stdout=self.stdout, leap_timeout=2)
        self.task = asyncio.create_task(self.server.start())
        await asyncio.wait_for(self.server.listening.wait(), timeout=2)
        self.viewer = None

    async def asyncTearDown(self) -> None:
        if self.viewer is not None:
            await self.viewer.close()
        self.stdin.feed_eof()
        try:
            await asyncio.wait_for(self.task, timeout=2)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            self.task.cancel()

    async def _send(self, message: dict) -> None:
        self.stdin.feed_data((json.dumps(message) + "\n").encode("utf-8"))

    async def _recv(self) -> dict:
        return await asyncio.wait_for(self.stdout.lines.get(), timeout=2)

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
        await self._send({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        initialize = await self._recv()
        await self._send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = await self._recv()

        self.assertEqual("firestorm-inventory", initialize["result"]["serverInfo"]["name"])
        names = [tool["name"] for tool in tools["result"]["tools"]]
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

    def test_newline_frame_round_trip(self):
        stream = io.StringIO()
        payload = {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
        stream.write(json.dumps(payload) + "\n")
        stream.seek(0)
        line = stream.readline()
        self.assertTrue(line.endswith("\n"))
        self.assertNotIn("Content-Length", line)
        self.assertEqual(payload, json.loads(line))

    async def test_notification_has_no_response(self):
        await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        await self._send({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        initialize = await self._recv()
        self.assertEqual(1, initialize["id"])

    async def test_unknown_method_is_request_error(self):
        await self._send({"jsonrpc": "2.0", "id": 9, "method": "nope"})
        response = await self._recv()
        self.assertEqual(-32601, response["error"]["code"])
        self.assertNotIn("result", response)

    async def test_tool_without_leap_fails_at_once(self):
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "inventory.get_ui_state", "arguments": {}},
            }
        )
        response = await self._recv()
        self.assertTrue(response["result"]["isError"])
        self.assertIn("LEAP is unavailable", response["result"]["content"][0]["text"])

    async def test_tool_returns_viewer_reply(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "inventory.get_ui_state", "arguments": {"max_rows": 10}},
            }
        )
        command = await viewer.reply_next({"result": "completed", "rows": []})
        self.assertEqual("LLInventory", command["pump"])
        self.assertEqual("getUIState", command["data"]["op"])
        response = await self._recv()
        self.assertEqual("completed", response["result"]["structuredContent"]["result"])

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
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "session.login_state", "arguments": {}},
            }
        )
        command = await viewer.reply_next({"str": "STATE_LOGIN_WAIT", "enum": 4})
        self.assertEqual("getStartupState", command["data"]["op"])
        response = await self._recv()
        self.assertEqual("STATE_LOGIN_WAIT", response["result"]["structuredContent"]["str"])

    async def test_mcp_replace_drops_second_client(self):
        first = await self._connect_viewer()
        second = FakeViewer("127.0.0.1", self.server.bound_port)
        await second.connect()
        await asyncio.sleep(0.05)
        self.assertTrue(second.reader.at_eof() or second.writer.is_closing())
        await second.close()

        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "inventory.open_panel", "arguments": {}},
            }
        )
        command = await first.reply_next({"result": "completed"})
        self.assertEqual("openPanel", command["data"]["op"])
        response = await self._recv()
        self.assertEqual("completed", response["result"]["structuredContent"]["result"])

    async def test_stdin_eof_during_call(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        await asyncio.wait_for(_read_leap(viewer.reader), timeout=2)
        self.stdin.feed_eof()
        await asyncio.wait_for(self.task, timeout=2)
        self.assertTrue(self.task.done())

    async def test_selection_change_before_delete_confirm(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 8,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        command = await viewer.reply_next(
            {
                "result": "awaiting_input",
                "continuation_id": continuation,
                "prompt": "Delete selected items?",
            }
        )
        self.assertEqual("deleteSelection", command["data"]["op"])
        first = await self._recv()
        self.assertEqual("awaiting_input", first["result"]["structuredContent"]["result"])

        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "inventory.continue_action",
                    "arguments": {"continuation_id": continuation, "arguments": {"ok": True}},
                },
            }
        )
        command = await viewer.reply_next({"result": "stale"})
        self.assertEqual("continueAction", command["data"]["op"])
        second = await self._recv()
        self.assertEqual("stale", second["result"]["structuredContent"]["result"])
        self.assertIn("inventory.delete", WRITE_TOOLS)

    async def test_stdin_stays_readable_during_call(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "inventory.get_ui_state", "arguments": {}},
            }
        )
        await asyncio.sleep(0.05)
        await self._send({"jsonrpc": "2.0", "id": 11, "method": "tools/list"})
        tools = await self._recv()
        self.assertEqual(11, tools["id"])
        await viewer.reply_next({"result": "completed"})
        state = await self._recv()
        self.assertEqual(10, state["id"])

    async def test_ping(self):
        await self._send({"jsonrpc": "2.0", "id": 12, "method": "ping"})
        response = await self._recv()
        self.assertEqual(12, response["id"])
        self.assertEqual({}, response["result"])

    async def test_dropped_tool_is_unknown(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "inventory.enter_single_folder", "arguments": {}},
            }
        )
        response = await self._recv()
        self.assertEqual(-32602, response["error"]["code"])
        self.assertIn("Unknown tool", response["error"]["message"])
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
        for index, status in enumerate(statuses, start=20):
            await self._send(
                {
                    "jsonrpc": "2.0",
                    "id": index,
                    "method": "tools/call",
                    "params": {"name": "inventory.get_ui_state", "arguments": {}},
                }
            )
            await viewer.reply_next({"result": status})
            response = await self._recv()
            content = response["result"]["structuredContent"]
            self.assertEqual(status, content["result"])
            self.assertFalse(response["result"].get("isError"))

    async def test_paste_partial_includes_inspect_message(self):
        viewer = await self._connect_viewer()
        folder_id = str(uuid.uuid4())
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 30,
                "method": "tools/call",
                "params": {"name": "inventory.paste", "arguments": {"folder_id": folder_id}},
            }
        )
        command = await viewer.reply_next({"result": "completed_partial", "folder_id": folder_id})
        self.assertEqual("pasteInto", command["data"]["op"])
        response = await self._recv()
        content = response["result"]["structuredContent"]
        self.assertEqual("completed_partial", content["result"])
        self.assertEqual(PASTE_PARTIAL_MESSAGE, content["message"])

    async def test_incomplete_list_includes_load_state_message(self):
        viewer = await self._connect_viewer()
        folder_id = str(uuid.uuid4())
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 31,
                "method": "tools/call",
                "params": {
                    "name": "inventory.get_direct_descendants",
                    "arguments": {"folder_id": folder_id},
                },
            }
        )
        command = await viewer.reply_next({"result": "incomplete", "categories": [], "items": []})
        self.assertEqual("getUserDirectDescendants", command["data"]["op"])
        response = await self._recv()
        content = response["result"]["structuredContent"]
        self.assertEqual("incomplete", content["result"])
        self.assertEqual(INCOMPLETE_LIST_MESSAGE, content["message"])

    async def test_write_timeout_is_unknown_and_not_retried(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 32,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        first = await asyncio.wait_for(_read_leap(viewer.reader), timeout=2)
        self.assertEqual("deleteSelection", first["data"]["op"])
        response = await asyncio.wait_for(self.stdout.lines.get(), timeout=4)
        self.assertTrue(response["result"]["isError"])
        self.assertIn("unknown outcome", response["result"]["content"][0]["text"])
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(_read_leap(viewer.reader), timeout=0.3)

    async def test_notification_respond_refuses_inventory_prompt(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 33,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        await viewer.reply_next(
            {
                "result": "awaiting_input",
                "continuation_id": continuation,
                "prompt": "Delete selected items?",
            }
        )
        first = await self._recv()
        self.assertEqual("awaiting_input", first["result"]["structuredContent"]["result"])
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 34,
                "method": "tools/call",
                "params": {
                    "name": "notification.respond",
                    "arguments": {"uuid": continuation, "response": {"ok": True}},
                },
            }
        )
        refused = await self._recv()
        content = refused["result"]["structuredContent"]
        self.assertEqual("rejected", content["result"])
        self.assertIn("inventory", content["reason"])
        self.assertEqual(["deleteSelection"], [item["data"]["op"] for item in viewer.commands])
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(_read_leap(viewer.reader), timeout=0.3)

    async def test_wait_ready_is_one_viewer_wait(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 35,
                "method": "tools/call",
                "params": {"name": "session.wait_ready", "arguments": {"timeout_seconds": 5}},
            }
        )
        command = await viewer.reply_next({"result": "completed", "state": "STATE_STARTED"})
        self.assertEqual("waitReady", command["data"]["op"])
        self.assertEqual(5, command["data"]["timeout_seconds"])
        response = await self._recv()
        self.assertEqual("STATE_STARTED", response["result"]["structuredContent"]["state"])
        self.assertEqual(1, len(viewer.commands))

    async def test_login_commits_live_button(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 36,
                "method": "tools/call",
                "params": {"name": "session.login", "arguments": {}},
            }
        )
        command = await viewer.reply_next({"result": "completed"})
        self.assertEqual("LLPanelLogin", command["pump"])
        self.assertEqual("commitLogin", command["data"]["op"])
        response = await self._recv()
        self.assertEqual("completed", response["result"]["structuredContent"]["result"])

    async def test_probe_does_not_take_leap_slot(self):
        probe_reader, probe_writer = await asyncio.open_connection("127.0.0.1", self.server.bound_port)
        probe_writer.write(b"GET / HTTP/1.0\r\n\r\n")
        await probe_writer.drain()
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 40,
                "method": "tools/call",
                "params": {"name": "inventory.open_panel", "arguments": {}},
            }
        )
        command = await viewer.reply_next({"result": "completed"})
        self.assertEqual("openPanel", command["data"]["op"])
        response = await self._recv()
        self.assertEqual("completed", response["result"]["structuredContent"]["result"])
        probe_writer.close()
        try:
            await probe_writer.wait_closed()
        except Exception:
            pass
        self.assertIsNotNone(probe_reader)

    async def test_oversized_line_does_not_stop_server(self):
        oversized = b"{" + (b"a" * (MCP_FRAME_LIMIT + 8)) + b"}\n"
        self.stdin.feed_data(oversized)
        error = await self._recv()
        self.assertEqual(-32700, error["error"]["code"])
        await self._send({"jsonrpc": "2.0", "id": 41, "method": "ping"})
        response = await self._recv()
        self.assertEqual(41, response["id"])

    async def test_malformed_cancel_does_not_stop_server(self):
        await self._send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": "bad"})
        await self._send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": []},
            }
        )
        await self._send({"jsonrpc": "2.0", "id": 42, "method": "ping"})
        response = await self._recv()
        self.assertEqual(42, response["id"])

    async def test_late_cancel_does_not_block_reused_id(self):
        await self._send({"jsonrpc": "2.0", "id": 5, "method": "ping"})
        first = await self._recv()
        self.assertEqual(5, first["id"])
        await self._send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": 5},
            }
        )
        await self._send({"jsonrpc": "2.0", "id": 5, "method": "ping"})
        second = await self._recv()
        self.assertEqual(5, second["id"])
        self.assertEqual({}, second["result"])

    async def test_read_timeout_has_message(self):
        viewer = await self._connect_viewer()
        self.server._leap_timeout = 0.2
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 52,
                "method": "tools/call",
                "params": {"name": "inventory.get_root", "arguments": {}},
            }
        )
        await asyncio.wait_for(_read_leap(viewer.reader), timeout=2)
        response = await asyncio.wait_for(self.stdout.lines.get(), timeout=2)
        self.assertTrue(response["result"]["isError"])
        self.assertEqual("LEAP request timed out", response["result"]["content"][0]["text"])

    async def test_cancel_before_start_skips_write(self):
        viewer = await self._connect_viewer()
        request = {
            "jsonrpc": "2.0",
            "id": 43,
            "method": "tools/call",
            "params": {"name": "inventory.delete", "arguments": {}},
        }
        cancel = {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 43},
        }
        self.stdin.feed_data((json.dumps(request) + "\n" + json.dumps(cancel) + "\n").encode("utf-8"))
        await asyncio.sleep(0.05)
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(_read_leap(viewer.reader), timeout=0.3)
        await self._send({"jsonrpc": "2.0", "id": 44, "method": "ping"})
        response = await self._recv()
        self.assertEqual(44, response["id"])

    async def test_viewer_error_sets_is_error(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 45,
                "method": "tools/call",
                "params": {"name": "inventory.get_ui_state", "arguments": {}},
            }
        )
        await viewer.reply_next({"error": "unavailable"})
        response = await self._recv()
        self.assertTrue(response["result"]["isError"])
        self.assertEqual("unavailable", response["result"]["structuredContent"]["error"])

    async def test_array_or_object_id_is_invalid_request(self):
        await self._send({"jsonrpc": "2.0", "id": [], "method": "ping"})
        array_reply = await self._recv()
        self.assertIsNone(array_reply["id"])
        self.assertEqual(-32600, array_reply["error"]["code"])
        await self._send({"jsonrpc": "2.0", "id": {"n": 1}, "method": "ping"})
        object_reply = await self._recv()
        self.assertIsNone(object_reply["id"])
        self.assertEqual(-32600, object_reply["error"]["code"])
        await self._send({"jsonrpc": "2.0", "id": 48, "method": "ping"})
        response = await self._recv()
        self.assertEqual(48, response["id"])

    async def test_owned_prompt_matches_uuid_without_hyphens(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 46,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        await viewer.reply_next(
            {
                "result": "awaiting_input",
                "continuation_id": continuation,
                "prompt": "Delete selected items?",
            }
        )
        first = await self._recv()
        self.assertEqual("awaiting_input", first["result"]["structuredContent"]["result"])
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 47,
                "method": "tools/call",
                "params": {
                    "name": "notification.respond",
                    "arguments": {"uuid": continuation.replace("-", ""), "response": {"ok": True}},
                },
            }
        )
        refused = await self._recv()
        content = refused["result"]["structuredContent"]
        self.assertEqual("rejected", content["result"])
        self.assertIn("inventory", content["reason"])

    async def test_continue_clears_owned_prompt(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        notification = str(uuid.uuid4())
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 49,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        await viewer.reply_next(
            {
                "result": "awaiting_input",
                "continuation_id": continuation,
                "notification_uuid": notification,
                "prompt": "Delete selected items?",
            }
        )
        first = await self._recv()
        self.assertEqual("awaiting_input", first["result"]["structuredContent"]["result"])
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 50,
                "method": "tools/call",
                "params": {
                    "name": "inventory.continue_action",
                    "arguments": {
                        "continuation_id": continuation,
                        "arguments": {"accept": True},
                    },
                },
            }
        )
        await viewer.reply_next({"result": "completed"})
        second = await self._recv()
        self.assertEqual("completed", second["result"]["structuredContent"]["result"])
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 51,
                "method": "tools/call",
                "params": {
                    "name": "notification.respond",
                    "arguments": {"uuid": notification, "response": {"Yes": True}},
                },
            }
        )
        await viewer.reply_next({"result": "stale", "reason": "notification is not open"})
        third = await self._recv()
        self.assertEqual("stale", third["result"]["structuredContent"]["result"])

    async def test_missing_method_is_invalid_request(self):
        await self._send({"jsonrpc": "2.0", "id": 53})
        response = await self._recv()
        self.assertIsNone(response["id"])
        self.assertEqual(-32600, response["error"]["code"])

    async def test_boolean_cancel_does_not_cancel_integer_id(self):
        viewer = await self._connect_viewer()
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        command = await asyncio.wait_for(_read_leap(viewer.reader), timeout=2)
        await self._send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/cancelled",
                "params": {"requestId": True},
            }
        )
        await asyncio.sleep(0.05)
        self.assertTrue(self.stdout.lines.empty())
        viewer.writer.write(
            _leap_frame("reply_pump", {"result": "completed", "reqid": command["data"]["reqid"]})
        )
        await viewer.writer.drain()
        response = await self._recv()
        self.assertEqual(1, response["id"])
        self.assertEqual("completed", response["result"]["structuredContent"]["result"])

    async def test_mismatch_continue_keeps_owned_prompt(self):
        viewer = await self._connect_viewer()
        continuation = str(uuid.uuid4())
        notification = str(uuid.uuid4())
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 54,
                "method": "tools/call",
                "params": {"name": "inventory.delete", "arguments": {}},
            }
        )
        await viewer.reply_next(
            {
                "result": "awaiting_input",
                "continuation_id": continuation,
                "notification_uuid": notification,
                "prompt": "Delete selected items?",
            }
        )
        first = await self._recv()
        self.assertEqual("awaiting_input", first["result"]["structuredContent"]["result"])
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 55,
                "method": "tools/call",
                "params": {
                    "name": "inventory.continue_action",
                    "arguments": {
                        "continuation_id": str(uuid.uuid4()),
                        "arguments": {"accept": True},
                    },
                },
            }
        )
        await viewer.reply_next({"result": "stale", "reason": "continuation does not match"})
        second = await self._recv()
        self.assertEqual("stale", second["result"]["structuredContent"]["result"])
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": 56,
                "method": "tools/call",
                "params": {
                    "name": "notification.respond",
                    "arguments": {"uuid": notification, "response": {"Yes": True}},
                },
            }
        )
        refused = await self._recv()
        content = refused["result"]["structuredContent"]
        self.assertEqual("rejected", content["result"])
        self.assertIn("inventory", content["reason"])
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(_read_leap(viewer.reader), timeout=0.3)
