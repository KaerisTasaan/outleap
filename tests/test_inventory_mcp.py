import asyncio
import io
import json
import unittest
import uuid

import llsd
from llsd.serde_notation import LLSDNotationFormatter

from outleap.inventory_mcp import TOOLS, InventoryMCPServer, WRITE_TOOLS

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
        self.assertEqual(26, len(names))
        self.assertNotIn("inventory.select_object", names)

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
        self.assertEqual("postStartupState", command["data"]["op"])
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
