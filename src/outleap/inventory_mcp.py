"""Small external MCP server for Firestorm's inventory surface."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from typing import Any, Awaitable, Callable, Dict, Optional

from .api_wrappers import (
    LLFloaterRegAPI,
    LLInventoryAPI,
    LLUIAPI,
    LLViewerControlAPI,
    LLWindowAPI,
)
from .client import LEAPClient
from .protocol import LEAPProtocol


TOOLS = {
    "inventory.get_ui_state": {
        "description": "Return bounded active inventory panel state.",
        "inputSchema": {
            "type": "object",
            "properties": {"max_rows": {"type": "integer", "minimum": 1, "maximum": 100}},
        },
    },
    "inventory.expand_folder": {
        "description": "Expand a folder in the active inventory panel.",
        "inputSchema": {"type": "object", "required": ["folder_id"]},
    },
    "inventory.collapse_folder": {
        "description": "Collapse a folder in the active inventory panel.",
        "inputSchema": {"type": "object", "required": ["folder_id"]},
    },
    "inventory.select_object": {
        "description": "Select an object in the active inventory panel.",
        "inputSchema": {"type": "object", "required": ["object_id"]},
    },
    "inventory.set_filter": {
        "description": "Set the active inventory panel filter.",
        "inputSchema": {"type": "object", "required": ["filter"]},
    },
    "inventory.set_sort": {
        "description": "Set the active inventory panel sort order.",
        "inputSchema": {"type": "object", "required": ["sort_order"]},
    },
    "inventory.set_view_mode": {
        "description": "Set the active inventory panel view mode.",
        "inputSchema": {"type": "object", "required": ["view_mode"]},
    },
    "inventory.get_context_actions": {
        "description": "Return context action availability for an inventory object.",
        "inputSchema": {"type": "object", "required": ["object_id"]},
    },
    "inventory.resolve_link": {
        "description": "Resolve an inventory link without changing viewer state.",
        "inputSchema": {"type": "object", "required": ["object_id"]},
    },
    "inventory.get_items_info": {
        "description": "Return inventory objects by UUID.",
        "inputSchema": {
            "type": "object",
            "required": ["item_ids"],
            "properties": {"item_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.get_direct_descendants": {
        "description": "Return the direct children of one inventory folder.",
        "inputSchema": {"type": "object", "required": ["folder_id"]},
    },
    "inventory.rename_object": {
        "description": "Rename an inventory object through the inventory panel.",
        "inputSchema": {
            "type": "object",
            "required": ["object_id", "name"],
        },
    },
    "inventory.create_folder": {
        "description": "Create a child folder through the inventory panel.",
        "inputSchema": {
            "type": "object",
            "required": ["parent_id", "name"],
        },
    },
    "inventory.move_object": {
        "description": "Move an inventory object into a folder through the inventory panel.",
        "inputSchema": {
            "type": "object",
            "required": ["object_id", "folder_id"],
        },
    },
    "inventory.delete_object": {
        "description": "Move an empty inventory folder to Trash through the inventory panel.",
        "inputSchema": {"type": "object", "required": ["object_id"]},
    },
    "inventory.open_panel": {
        "description": "Open the inventory floater.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.login": {
        "description": "Click the Firestorm Log In button.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.apply_defaults": {
        "description": "Turn on Autorespond and Unavailable.",
        "inputSchema": {"type": "object", "properties": {}},
    },
}


def _uuid(value: Any) -> uuid.UUID:
    return uuid.UUID(str(value))


class InventoryMCPServer:
    def __init__(self, leap_host: str, leap_port: int):
        self._leap_host = leap_host
        self._leap_port = leap_port
        self._leap_ready = asyncio.Event()
        self._inventory: Optional[LLInventoryAPI] = None
        self._window: Optional[LLWindowAPI] = None
        self._ui: Optional[LLUIAPI] = None
        self._control: Optional[LLViewerControlAPI] = None
        self._floaters: Optional[LLFloaterRegAPI] = None
        self._leap_client: Optional[LEAPClient] = None
        self._leap_pending = False
        self._unavailable_on = False

    async def start(self) -> None:
        server = await asyncio.start_server(
            self._accept_leap, self._leap_host, self._leap_port, limit=10_000_000
        )
        try:
            await self._serve_mcp()
        finally:
            server.close()
            await server.wait_closed()
            if self._leap_client is not None:
                self._leap_client.disconnect()

    def _drop_leap(self) -> None:
        if self._leap_client is not None:
            self._leap_client.disconnect()
        self._leap_client = None
        self._inventory = None
        self._window = None
        self._ui = None
        self._control = None
        self._floaters = None
        self._leap_pending = False
        self._leap_ready.clear()

    async def _accept_leap(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._leap_client is not None and not self._leap_client.connected:
            self._drop_leap()
        if self._leap_client is not None or self._leap_pending:
            writer.close()
            await writer.wait_closed()
            return
        try:
            first = await asyncio.wait_for(reader.read(1), timeout=30)
        except Exception:
            writer.close()
            await writer.wait_closed()
            return
        # A LEAP frame starts with a decimal length. Drop HTTP and TLS probes.
        if not first or not first.isdigit():
            writer.close()
            await writer.wait_closed()
            return
        self._leap_pending = True
        client = LEAPClient(LEAPProtocol(_PrefixReader(reader, first), writer))
        try:
            await client.connect()
        except Exception:
            self._leap_pending = False
            writer.close()
            await writer.wait_closed()
            return
        self._leap_client = client
        self._inventory = LLInventoryAPI(client)
        self._window = LLWindowAPI(client)
        self._ui = LLUIAPI(client)
        self._control = LLViewerControlAPI(client)
        self._floaters = LLFloaterRegAPI(client)
        self._leap_pending = False
        self._leap_ready.set()

    async def _serve_mcp(self) -> None:
        while True:
            request = await asyncio.to_thread(_read_frame, sys.stdin.buffer)
            if request is None:
                return
            response = await self._handle(request)
            if response is not None:
                _write_frame(sys.stdout.buffer, response)

    async def _handle(self, request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = request.get("method")
        request_id = request.get("id")
        if method == "notifications/initialized":
            return None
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
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": [
                {"name": name, **details} for name, details in TOOLS.items()
            ]}}
        if method == "tools/call":
            try:
                result = await self._call_tool(request["params"]["name"], request["params"].get("arguments", {}))
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result, default=str)}],
                        "structuredContent": result,
                    },
                }
            except Exception as exc:
                if self._leap_client is not None and not self._leap_client.connected:
                    self._drop_leap()
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "isError": True,
                        "content": [{"type": "text", "text": str(exc)}],
                    },
                }
            except asyncio.CancelledError:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "isError": True,
                        "content": [{"type": "text", "text": "LEAP call cancelled"}],
                    },
                }
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"Unknown method: {method}"},
        }

    async def _call_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if self._leap_client is not None and not self._leap_client.connected:
            self._drop_leap()
        await asyncio.wait_for(self._leap_ready.wait(), timeout=10)
        if self._inventory is None:
            raise RuntimeError("LEAP is unavailable")
        calls: dict[str, Callable[[], Awaitable[dict[str, Any]]]] = {
            "inventory.get_ui_state": lambda: self._inventory.get_ui_state(args.get("max_rows", 100)),
            "inventory.expand_folder": lambda: self._inventory.expand_folder(_uuid(args["folder_id"])),
            "inventory.collapse_folder": lambda: self._inventory.collapse_folder(_uuid(args["folder_id"])),
            "inventory.select_object": lambda: self._inventory.select_object(_uuid(args["object_id"])),
            "inventory.set_filter": lambda: self._inventory.set_filter(args["filter"]),
            "inventory.set_sort": lambda: self._inventory.set_sort(args["sort_order"]),
            "inventory.set_view_mode": lambda: self._inventory.set_view_mode(args["view_mode"]),
            "inventory.get_context_actions": lambda: self._inventory.get_context_actions(_uuid(args["object_id"])),
            "inventory.resolve_link": lambda: self._inventory.resolve_link(_uuid(args["object_id"])),
            "inventory.get_items_info": lambda: self._inventory.get_items_info(
                [_uuid(item_id) for item_id in args["item_ids"]]
            ),
            "inventory.get_direct_descendants": lambda: self._inventory.get_direct_descendants(
                _uuid(args["folder_id"])
            ),
            "inventory.rename_object": lambda: self._rename_object(
                _uuid(args["object_id"]), str(args["name"])
            ),
            "inventory.create_folder": lambda: self._create_folder(
                _uuid(args["parent_id"]), str(args["name"])
            ),
            "inventory.move_object": lambda: self._move_object(
                _uuid(args["object_id"]), _uuid(args["folder_id"])
            ),
            "inventory.delete_object": lambda: self._delete_object(_uuid(args["object_id"])),
            "inventory.open_panel": self._open_panel,
            "session.login": self._login,
            "session.apply_defaults": self._apply_defaults,
        }
        if name not in calls:
            raise ValueError(f"Unknown inventory tool: {name}")
        return await asyncio.wait_for(calls[name](), timeout=40)

    async def _login(self) -> Dict[str, Any]:
        if self._window is None:
            raise RuntimeError("LEAP is unavailable")
        # A full getPaths walk of the login UI can drop the LEAP link.
        # //name uses LLUI recurse, so this finds connect_btn without that walk.
        path = "//connect_btn"
        info = await self._window.get_info(path)
        if info.get("error"):
            raise RuntimeError("Login button is absent")
        await self._window.mouse_click(path=path, button="LEFT")
        return {"clicked": path, "name": info.get("name", "connect_btn")}

    async def _object_info(self, object_id: uuid.UUID) -> Dict[str, Any]:
        if self._inventory is None:
            raise RuntimeError("LEAP is unavailable")
        reply = await self._inventory.get_items_info([object_id])
        key = str(object_id)
        for group in ("categories", "items"):
            found = reply.get(group, {}).get(key)
            if found:
                return found
        raise RuntimeError(f"Inventory object {object_id} was not found")

    async def _wait_for(self, predicate: Callable[[], Awaitable[bool]], label: str) -> None:
        for _ in range(30):
            if await predicate():
                return
            await asyncio.sleep(0.4)
        raise RuntimeError(f"Timed out waiting for {label}")

    async def _rename_object(self, object_id: uuid.UUID, name: str) -> Dict[str, Any]:
        if self._inventory is None:
            raise RuntimeError("LEAP is unavailable")
        before = await self._object_info(object_id)
        await self._inventory.rename_object(object_id, name)

        async def renamed() -> bool:
            return (await self._object_info(object_id)).get("name") == name

        await self._wait_for(renamed, f"rename of {object_id}")
        after = await self._object_info(object_id)
        return {"before": before, "after": after}

    async def _create_folder(self, parent_id: uuid.UUID, name: str) -> Dict[str, Any]:
        if self._inventory is None:
            raise RuntimeError("LEAP is unavailable")
        before = await self._inventory.get_direct_descendants(parent_id)
        await self._inventory.create_folder(parent_id, name)

        created: Dict[str, Any] = {}

        async def appeared() -> bool:
            nonlocal created
            children = await self._inventory.get_direct_descendants(parent_id)
            for child in children.get("categories", {}).values():
                if child.get("name") == name:
                    created = child
                    return True
            return False

        await self._wait_for(appeared, f"folder {name}")
        after = await self._inventory.get_direct_descendants(parent_id)
        return {"before": before, "created": created, "after": after}

    async def _move_object(self, object_id: uuid.UUID, folder_id: uuid.UUID) -> Dict[str, Any]:
        if self._inventory is None:
            raise RuntimeError("LEAP is unavailable")
        before = await self._object_info(object_id)
        await self._inventory.move_object(object_id, folder_id)

        async def moved() -> bool:
            return str((await self._object_info(object_id)).get("parent_id")) == str(folder_id)

        await self._wait_for(moved, f"move of {object_id}")
        after = await self._object_info(object_id)
        return {"before": before, "after": after}

    async def _delete_object(self, object_id: uuid.UUID) -> Dict[str, Any]:
        if self._inventory is None:
            raise RuntimeError("LEAP is unavailable")
        before = await self._object_info(object_id)
        original_parent = _uuid(before["parent_id"])
        await self._inventory.delete_object(object_id)
        trash_id = await self._inventory.get_basic_folder_id("trash")

        async def deleted() -> bool:
            try:
                info = await self._object_info(object_id)
            except Exception:
                return False
            return str(info.get("parent_id")) == str(trash_id)

        await self._wait_for(deleted, f"delete of {object_id}")
        after_parent = await self._inventory.get_direct_descendants(original_parent)
        return {"before": before, "trash_id": trash_id, "parent_after": after_parent}

    async def _open_panel(self) -> Dict[str, Any]:
        if self._floaters is None or self._inventory is None:
            raise RuntimeError("LEAP is unavailable")
        self._floaters.show_instance("inventory")
        await asyncio.sleep(1)
        return {"opened": "inventory"}

    async def _read_autorespond(self) -> bool:
        if self._control is None:
            raise RuntimeError("LEAP is unavailable")
        reply = await self._control.get("PerAccount", "FSAutorespondMode")
        value = reply.get("value", reply) if isinstance(reply, dict) else reply
        if isinstance(value, dict) and "value" in value:
            value = value["value"]
        return bool(value)

    async def _apply_defaults(self) -> Dict[str, Any]:
        if self._ui is None:
            raise RuntimeError("LEAP is unavailable")
        autorespond = await self._read_autorespond()
        if not autorespond:
            self._ui.call("World.SetAutorespond")
            await asyncio.sleep(0.4)
            autorespond = await self._read_autorespond()
        if not self._unavailable_on:
            self._ui.call("World.SetDoNotDisturb")
            self._unavailable_on = True
            await asyncio.sleep(0.4)
        return {"autorespond": autorespond, "unavailable": self._unavailable_on}


class _PrefixReader:
    """Replay one peeked byte before the rest of a StreamReader."""

    def __init__(self, reader: asyncio.StreamReader, prefix: bytes):
        self._reader = reader
        self._prefix = prefix

    def at_eof(self) -> bool:
        return not self._prefix and self._reader.at_eof()

    async def read(self, n: int = -1) -> bytes:
        if not self._prefix:
            return await self._reader.read(n)
        if n < 0:
            data = self._prefix + await self._reader.read()
            self._prefix = b""
            return data
        take = self._prefix[:n]
        self._prefix = self._prefix[n:]
        if len(take) < n:
            take += await self._reader.read(n - len(take))
        return take

    async def readexactly(self, n: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < n:
            chunk = await self.read(n - len(chunks))
            if not chunk:
                raise asyncio.IncompleteReadError(bytes(chunks), n)
            chunks.extend(chunk)
        return bytes(chunks)

    async def readuntil(self, separator: bytes = b"\n") -> bytes:
        buf = bytearray()
        while True:
            chunk = await self.read(1)
            if not chunk:
                raise asyncio.IncompleteReadError(bytes(buf), None)
            buf += chunk
            if buf.endswith(separator):
                return bytes(buf)


def _read_frame(stream: Any) -> Optional[Dict[str, Any]]:
    headers: Dict[str, str] = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        decoded = line.decode("ascii").strip()
        if not decoded:
            break
        key, value = decoded.split(":", 1)
        headers[key.lower()] = value.strip()
    length = int(headers["content-length"])
    return json.loads(stream.read(length))


def _write_frame(stream: Any, message: Dict[str, Any]) -> None:
    payload = json.dumps(message, separators=(",", ":"), default=str).encode("utf-8")
    stream.write(f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii"))
    stream.write(payload)
    stream.flush()


def main() -> None:
    host = os.environ.get("FIRESTORM_LEAP_HOST", "127.0.0.1")
    port = int(os.environ.get("FIRESTORM_LEAP_PORT", "9063"))
    asyncio.run(InventoryMCPServer(host, port).start())


if __name__ == "__main__":
    main()
