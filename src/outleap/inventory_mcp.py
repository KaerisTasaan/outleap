"""Stdio MCP server for Firestorm inventory and session LEAP commands."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional, TextIO

from .api_wrappers import (
    LLAgentAPI,
    LLAppViewerAPI,
    LLInventoryAPI,
    LLNotificationsAPI,
    LLPanelLoginAPI,
    LLStartUpAPI,
)
from .client import LEAPClient
from .protocol import LEAPProtocol

WRITE_TOOLS = {
    "inventory.expand_folder",
    "inventory.collapse_folder",
    "inventory.set_filter",
    "inventory.set_sort",
    "inventory.enter_single_folder",
    "inventory.leave_single_folder",
    "inventory.set_view_mode",
    "inventory.select",
    "inventory.add_to_selection",
    "inventory.remove_from_selection",
    "inventory.invoke_context_action",
    "inventory.continue_action",
    "inventory.rename",
    "inventory.create_folder",
    "inventory.move",
    "inventory.delete",
    "inventory.open_panel",
    "session.login",
    "session.quit",
    "session.apply_defaults",
    "notification.respond",
}

TOOLS = {
    "inventory.open_panel": {
        "description": "Open the inventory floater.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.get_ui_state": {
        "description": "Return bounded active inventory panel state.",
        "inputSchema": {
            "type": "object",
            "properties": {"max_rows": {"type": "integer", "minimum": 1, "maximum": 100}},
        },
    },
    "inventory.get_items_info": {
        "description": "Return inventory item and folder info for the given UUIDs.",
        "inputSchema": {
            "type": "object",
            "required": ["item_ids"],
            "properties": {"item_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.get_direct_descendants": {
        "description": "Return the direct children of one inventory folder.",
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}},
        },
    },
    "inventory.expand_folder": {
        "description": "Expand a folder in the active inventory panel.",
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}},
        },
    },
    "inventory.collapse_folder": {
        "description": "Collapse a folder in the active inventory panel.",
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}},
        },
    },
    "inventory.set_filter": {
        "description": "Set the active inventory panel filter.",
        "inputSchema": {
            "type": "object",
            "required": ["filter"],
            "properties": {"filter": {"type": "string"}},
        },
    },
    "inventory.set_sort": {
        "description": "Set desired inventory panel sort values.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sort_by": {"type": "string"},
                "folders_always_by_name": {"type": "boolean"},
                "system_folders_to_top": {"type": "boolean"},
            },
        },
    },
    "inventory.enter_single_folder": {
        "description": "Enter single-folder view on the default inventory floater.",
        "inputSchema": {
            "type": "object",
            "properties": {"folder_id": {"type": "string"}},
        },
    },
    "inventory.leave_single_folder": {
        "description": "Leave single-folder view on the default inventory floater.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.set_view_mode": {
        "description": "Set the active inventory panel view mode.",
        "inputSchema": {
            "type": "object",
            "required": ["view_mode"],
            "properties": {"view_mode": {"type": "string"}},
        },
    },
    "inventory.select": {
        "description": "Replace the active inventory panel selection.",
        "inputSchema": {
            "type": "object",
            "required": ["object_ids"],
            "properties": {"object_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.add_to_selection": {
        "description": "Add objects to the active inventory panel selection.",
        "inputSchema": {
            "type": "object",
            "required": ["object_ids"],
            "properties": {"object_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.remove_from_selection": {
        "description": "Remove objects from the active inventory panel selection.",
        "inputSchema": {
            "type": "object",
            "required": ["object_ids"],
            "properties": {"object_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.get_context_actions": {
        "description": "Return the live context menu for the current inventory selection.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.invoke_context_action": {
        "description": "Run one inventory context action by its stable ID.",
        "inputSchema": {
            "type": "object",
            "required": ["action_id"],
            "properties": {
                "action_id": {"type": "string"},
                "arguments": {"type": "object"},
            },
        },
    },
    "inventory.continue_action": {
        "description": "Continue an inventory action that returned awaiting_input.",
        "inputSchema": {
            "type": "object",
            "required": ["continuation_id"],
            "properties": {
                "continuation_id": {"type": "string"},
                "arguments": {"type": "object"},
            },
        },
    },
    "inventory.rename": {
        "description": "Rename one inventory object and wait for the stored name.",
        "inputSchema": {
            "type": "object",
            "required": ["object_id", "name"],
            "properties": {"object_id": {"type": "string"}, "name": {"type": "string"}},
        },
    },
    "inventory.create_folder": {
        "description": "Create a folder on the selected parent and return the new UUID.",
        "inputSchema": {
            "type": "object",
            "required": ["name"],
            "properties": {"name": {"type": "string"}, "parent_id": {"type": "string"}},
        },
    },
    "inventory.move": {
        "description": "Move the bound inventory selection into one folder.",
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}},
        },
    },
    "inventory.delete": {
        "description": "Run Delete on the current inventory selection.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.resolve_link": {
        "description": "Resolve an inventory link without changing viewer state.",
        "inputSchema": {
            "type": "object",
            "required": ["object_id"],
            "properties": {"object_id": {"type": "string"}},
        },
    },
    "session.login": {
        "description": "Start login through the public reply-bearing connect entry.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.login_state": {
        "description": "Read the current viewer StartupState.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.wait_ready": {
        "description": "Wait until the viewer StartupState is STATE_STARTED.",
        "inputSchema": {
            "type": "object",
            "properties": {"timeout_seconds": {"type": "number"}},
        },
    },
    "session.quit": {
        "description": "Ask Firestorm to quit through the File.Quit path.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.apply_defaults": {
        "description": "Set Autorespond and Unavailable on and return both values.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "notification.list": {
        "description": "List notifications on one channel.",
        "inputSchema": {
            "type": "object",
            "properties": {"channel": {"type": "string"}},
        },
    },
    "notification.respond": {
        "description": "Respond to one notification and return the viewer reply.",
        "inputSchema": {
            "type": "object",
            "required": ["uuid", "response"],
            "properties": {"uuid": {"type": "string"}, "response": {"type": "object"}},
        },
    },
}


class UnknownOutcome(Exception):
    """A write was sent and no definitive viewer reply arrived."""


def _uuid(value: Any) -> uuid.UUID:
    return uuid.UUID(str(value))


def _uuid_list(values: Any) -> list:
    return [_uuid(value) for value in values]


class InventoryMCPServer:
    def __init__(
        self,
        leap_host: str,
        leap_port: int,
        stdin: Optional[asyncio.StreamReader] = None,
        stdout: Optional[TextIO] = None,
        leap_timeout: float = 30.0,
    ):
        self._leap_host = leap_host
        self._leap_port = leap_port
        self._stdin = stdin
        self._stdout = stdout
        self._leap_timeout = leap_timeout
        self._slot_held = False
        self._leap_client: Optional[LEAPClient] = None
        self._inventory: Optional[LLInventoryAPI] = None
        self._login: Optional[LLPanelLoginAPI] = None
        self._startup: Optional[LLStartUpAPI] = None
        self._app: Optional[LLAppViewerAPI] = None
        self._agent: Optional[LLAgentAPI] = None
        self._notifications: Optional[LLNotificationsAPI] = None
        self._session_watch: Optional[asyncio.Task] = None
        self._stdout_lock = asyncio.Lock()
        self._inflight: Dict[Any, asyncio.Task] = {}
        self._write_sent: Dict[Any, bool] = {}
        self._cancelled: set = set()
        self.bound_port: Optional[int] = None
        self.listening = asyncio.Event()

    async def start(self) -> None:
        server = await asyncio.start_server(self._accept_leap, self._leap_host, self._leap_port)
        sockets = server.sockets or []
        if sockets:
            self.bound_port = sockets[0].getsockname()[1]
        self.listening.set()
        try:
            await self._serve_mcp()
        finally:
            server.close()
            await server.wait_closed()
            await self._drop_session(self._leap_client)

    async def _accept_leap(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._slot_held:
            writer.close()
            await writer.wait_closed()
            return
        self._slot_held = True
        client = LEAPClient(LEAPProtocol(reader, writer))
        try:
            await client.connect()
        except Exception:
            client.disconnect()
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            self._clear_slot(client)
            return
        self._install_session(client)

    def _install_session(self, client: LEAPClient) -> None:
        self._leap_client = client
        self._inventory = LLInventoryAPI(client)
        self._login = LLPanelLoginAPI(client)
        self._startup = LLStartUpAPI(client)
        self._app = LLAppViewerAPI(client)
        self._agent = LLAgentAPI(client)
        self._notifications = LLNotificationsAPI(client)
        self._session_watch = asyncio.create_task(self._watch_session(client))

    async def _watch_session(self, client: LEAPClient) -> None:
        await client.shutdown_event.wait()
        self._clear_slot(client)

    def _clear_slot(self, client: Optional[LEAPClient]) -> None:
        if client is not None and self._leap_client is not None and client is not self._leap_client:
            return
        if self._session_watch is not None and self._session_watch is not asyncio.current_task():
            self._session_watch.cancel()
        self._session_watch = None
        self._leap_client = None
        self._inventory = None
        self._login = None
        self._startup = None
        self._app = None
        self._agent = None
        self._notifications = None
        self._slot_held = False

    async def _drop_session(self, client: Optional[LEAPClient]) -> None:
        if client is None:
            self._clear_slot(None)
            return
        client.disconnect()
        self._clear_slot(client)

    async def _serve_mcp(self) -> None:
        reader = self._stdin
        if reader is None:
            reader = asyncio.StreamReader()
            protocol = asyncio.StreamReaderProtocol(reader)
            await asyncio.get_running_loop().connect_read_pipe(lambda: protocol, sys.stdin)
        pending: set = set()
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    request = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    await self._write_message(
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": "Parse error"},
                        }
                    )
                    continue
                if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                    await self._write_message(
                        {
                            "jsonrpc": "2.0",
                            "id": request.get("id") if isinstance(request, dict) else None,
                            "error": {"code": -32600, "message": "Invalid Request"},
                        }
                    )
                    continue
                if "id" not in request:
                    await self._handle_notification(request)
                    continue
                task = asyncio.create_task(self._run_request(request))
                pending.add(task)
                task.add_done_callback(pending.discard)
        finally:
            for task in list(pending):
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    async def _handle_notification(self, request: Dict[str, Any]) -> None:
        method = request.get("method")
        if method == "notifications/cancelled":
            request_id = (request.get("params") or {}).get("requestId")
            self._cancelled.add(request_id)
            task = self._inflight.get(request_id)
            if task is not None:
                task.cancel()
            return
        # notifications/initialized and other notices need no reply.

    async def _run_request(self, request: Dict[str, Any]) -> None:
        request_id = request.get("id")
        self._inflight[request_id] = asyncio.current_task()
        self._write_sent[request_id] = False
        try:
            response = await self._handle(request)
        except asyncio.CancelledError:
            if request_id in self._cancelled and not self._write_sent.get(request_id):
                return
            if self._write_sent.get(request_id):
                response = self._tool_error(request_id, "unknown outcome")
            else:
                response = self._tool_error(request_id, "LEAP is unavailable")
        finally:
            self._inflight.pop(request_id, None)
            self._write_sent.pop(request_id, None)
            self._cancelled.discard(request_id)
        if response is not None:
            await self._write_message(response)

    async def _handle(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = request.get("method")
        request_id = request.get("id")
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "firestorm-inventory", "version": "0.1.0"},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": request_id, "result": {}}
        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {"tools": [{"name": name, **details} for name, details in TOOLS.items()]},
            }
        if method == "tools/call":
            params = request.get("params")
            if not isinstance(params, dict) or "name" not in params:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32602, "message": "Invalid params"},
                }
            try:
                result = await self._call_tool(request_id, params["name"], params.get("arguments") or {})
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result, default=str)}],
                        "structuredContent": result,
                    },
                }
            except UnknownOutcome:
                return self._tool_error(request_id, "unknown outcome")
            except Exception as exc:
                return self._tool_error(request_id, str(exc))
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"Unknown method: {method}"},
        }

    def _tool_error(self, request_id: Any, message: str) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "isError": True,
                "content": [{"type": "text", "text": message}],
            },
        }

    async def _call_tool(self, request_id: Any, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if (
            self._leap_client is None
            or not self._leap_client.connected
            or self._inventory is None
            or self._login is None
            or self._startup is None
            or self._app is None
            or self._agent is None
            or self._notifications is None
        ):
            raise RuntimeError("LEAP is unavailable")
        calls: Dict[str, Callable[[], Awaitable[Dict[str, Any]]]] = {
            "inventory.open_panel": lambda: self._inventory.open_panel(),
            "inventory.get_ui_state": lambda: self._inventory.get_ui_state(args.get("max_rows", 100)),
            "inventory.get_items_info": lambda: self._inventory.get_items_info(_uuid_list(args["item_ids"])),
            "inventory.get_direct_descendants": lambda: self._inventory.get_direct_descendants(
                _uuid(args["folder_id"])
            ),
            "inventory.expand_folder": lambda: self._inventory.expand_folder(_uuid(args["folder_id"])),
            "inventory.collapse_folder": lambda: self._inventory.collapse_folder(_uuid(args["folder_id"])),
            "inventory.set_filter": lambda: self._inventory.set_filter(args["filter"]),
            "inventory.set_sort": lambda: self._inventory.set_sort(
                sort_by=args.get("sort_by"),
                folders_always_by_name=args.get("folders_always_by_name"),
                system_folders_to_top=args.get("system_folders_to_top"),
            ),
            "inventory.enter_single_folder": lambda: self._inventory.enter_single_folder(
                _uuid(args["folder_id"]) if args.get("folder_id") else None
            ),
            "inventory.leave_single_folder": lambda: self._inventory.leave_single_folder(),
            "inventory.set_view_mode": lambda: self._inventory.set_view_mode(args["view_mode"]),
            "inventory.select": lambda: self._inventory.select_objects(_uuid_list(args["object_ids"])),
            "inventory.add_to_selection": lambda: self._inventory.add_to_selection(
                _uuid_list(args["object_ids"])
            ),
            "inventory.remove_from_selection": lambda: self._inventory.remove_from_selection(
                _uuid_list(args["object_ids"])
            ),
            "inventory.get_context_actions": lambda: self._inventory.get_context_actions(),
            "inventory.invoke_context_action": lambda: self._inventory.invoke_context_action(
                args["action_id"], args.get("arguments")
            ),
            "inventory.continue_action": lambda: self._inventory.continue_action(
                _uuid(args["continuation_id"]), args.get("arguments")
            ),
            "inventory.rename": lambda: self._inventory.rename_object(_uuid(args["object_id"]), args["name"]),
            "inventory.create_folder": lambda: self._inventory.create_folder(
                args["name"], _uuid(args["parent_id"]) if args.get("parent_id") else None
            ),
            "inventory.move": lambda: self._inventory.move_objects(_uuid(args["folder_id"])),
            "inventory.delete": lambda: self._inventory.delete_selection(),
            "inventory.resolve_link": lambda: self._inventory.resolve_link(_uuid(args["object_id"])),
            "session.login": lambda: self._login.click_connect(),
            "session.login_state": lambda: self._startup.get_startup_state(),
            "session.wait_ready": lambda: self._wait_ready(args.get("timeout_seconds", 120)),
            "session.quit": lambda: self._app.user_quit(),
            "session.apply_defaults": lambda: self._agent.apply_session_defaults(),
            "notification.list": lambda: self._notifications.list_channel_notifications(
                args.get("channel", "Visible")
            ),
            "notification.respond": lambda: self._notifications.respond_with_reply(
                _uuid(args["uuid"]), args["response"]
            ),
        }
        if name not in calls:
            raise ValueError(f"Unknown inventory tool: {name}")
        try:
            result = calls[name]()
            if name in WRITE_TOOLS:
                self._write_sent[request_id] = True
            timeout = self._leap_timeout
            if name == "session.wait_ready":
                timeout = None
            return await asyncio.wait_for(result, timeout=timeout)
        except asyncio.TimeoutError as exc:
            if name in WRITE_TOOLS:
                raise UnknownOutcome("unknown outcome") from exc
            raise
        except asyncio.CancelledError:
            raise
        except Exception:
            if name in WRITE_TOOLS and (self._leap_client is None or not self._leap_client.connected):
                raise UnknownOutcome("unknown outcome")
            raise

    async def _wait_ready(self, timeout_seconds: Any) -> Dict[str, Any]:
        try:
            timeout = float(timeout_seconds)
        except (TypeError, ValueError) as exc:
            raise ValueError("timeout_seconds must be a number") from exc
        if timeout <= 0 or timeout > 300:
            raise ValueError("timeout_seconds must be greater than 0 and at most 300")
        deadline = asyncio.get_running_loop().time() + timeout
        last: Dict[str, Any] = {}
        while True:
            last = await asyncio.wait_for(self._startup.get_startup_state(), timeout=self._leap_timeout)
            if last.get("state") == "STATE_STARTED":
                ready = dict(last)
                ready["result"] = "completed"
                return ready
            if asyncio.get_running_loop().time() >= deadline:
                return {
                    "result": "rejected",
                    "state": last.get("state"),
                    "reason": "timeout",
                }
            await asyncio.sleep(0.5)

    async def _write_message(self, message: Dict[str, Any]) -> None:
        payload = json.dumps(message, separators=(",", ":"), default=str) + "\n"
        async with self._stdout_lock:
            stream = self._stdout if self._stdout is not None else sys.stdout
            stream.write(payload)
            stream.flush()


def main() -> None:
    host = os.environ.get("FIRESTORM_LEAP_HOST", "127.0.0.1")
    port = int(os.environ.get("FIRESTORM_LEAP_PORT", "9063"))
    asyncio.run(InventoryMCPServer(host, port).start())


if __name__ == "__main__":
    main()
