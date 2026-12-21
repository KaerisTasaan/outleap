# LEAP inventory design

This file is the design plan for inventory control of Firestorm through LEAP, and for the MCP server that calls that LEAP surface.

Firestorm speaks LEAP. MCP lives only in this Outleap fork. The two names stay in their own layers.

## Purpose

An agent that must act in Firestorm uses MCP tools. Those tools call Outleap. Outleap sends LEAP commands. Firestorm runs the command on the viewer and returns one LEAP reply.

Desktop clicks stay out of the operation path.

The agent can:

- open the inventory panel
- read names and children
- expand and collapse folders
- set the filter
- set sort
- enter and leave single-folder view
- set view mode
- set, add, and remove selection
- rename, create a folder, move, and delete
- list and run inventory context menu actions
- log in
- quit Firestorm
- set Autorespond and Unavailable on

Later context menu commands use the same list and invoke path.

## Layers

| Layer | Owns | Leaves alone |
| --- | --- | --- |
| Firestorm C++ | LEAP pumps, LLSD commands, inventory panel, session | MCP, JSON-RPC, Supergateway, tool names |
| LEAP protocol | `length:payload` frames, map with `pump` and `data` | MCP, inventory policy, reconnect |
| Outleap LEAP client | Frame read and write, `reqid`, typed wrappers | MCP tool names, viewer mutation rules |
| `outleap-agent` | Copy LEAP bytes between viewer stdio and TCP 9063 | MCP methods, inventory rules, redial |
| `inventory_mcp.py` | MCP stdio tools, one `LEAPClient`, wrapper calls | LEAP framing, LLSD parse |
| Supergateway | HTTP transit to the MCP stdio child | LEAP, inventory policy |

Firestorm C++ has no MCP types, files, or method names.

## LEAP protocol

`indra/llcommon/llleap.cpp` stays unchanged.

Firestorm writes the hello and later replies as binary LLSD. Each frame is a decimal length, a colon, and the payload. Outleap reads that frame with `readuntil` and `readexactly`, then parses binary or notation LLSD. Outleap writes notation LLSD. Firestorm parses child stdout with `LLSDNotationParser` and requires `pump` and `data`.

A command that expects a reply carries `reply` and `reqid`. Each request returns one result: `completed`, `rejected`, `awaiting_input`, `unsupported`, or `stale`. A continuation is a new request with its own reply.

`LEAPClient` matches the future by `reqid`. If that future is already done, Outleap ignores the late reply.

## MCP transport

The MCP server reads and writes newline-delimited UTF-8 JSON-RPC on stdio. Each message is one JSON object and one newline. Stdout writes stay serial. The server handles initialize, notifications, and cancellation. Request errors and tool errors stay distinct. MCP keeps stdin readable while a LEAP call is pending.

Supergateway accepts HTTP and talks stdio to this process. The MCP process does not speak HTTP.

## Processes

Four processes take part:

1. Supergateway
2. `firestorm-inventory-mcp`
3. Firestorm
4. `outleap-agent`

MCP listens on TCP 9063 before Firestorm starts. Stock `outleap-agent` dials 9063 once, then reads the viewer hello. Firestorm starts that child once per viewer run, from `LeapCommand`. Firestorm talks LEAP to that child. MCP is the TCP peer of the agent.

## Process lifetime

Close Firestorm while MCP stays up. Firestorm cleanup deletes `LLLeap` instances. Destroying the attached `LLProcess` kills the agent child. MCP sees TCP end, clears that client on `shutdown_event`, and keeps listen. The next Firestorm run can connect.

Close MCP while Firestorm stays up. MCP closes the TCP socket. Stock `agent.py` sees TCP EOF on one forwarder. Viewer stdin stays open, so `asyncio.gather` keeps the agent process alive. The agent does not dial again. Firestorm does not start a second LEAP child. The agent process dies when Firestorm exits. A new MCP listen has no agent that will connect. Start Firestorm again after MCP listens.

Stop MCP while Firestorm stays up. The run must show three facts: the TCP session ends, the agent process stays up, and a new MCP listen does not attach.

Start Firestorm before MCP listens. Stock agent dial fails. That viewer run has no LEAP session on 9063.

Close one HTTP client session while Supergateway keeps the MCP child. The MCP process stays up. The LEAP session stays up.

Stop Supergateway and lose the MCP child while Firestorm stays up. This matches a close of MCP. Start Firestorm again after the new MCP listens.

One Firestorm run and one MCP listen form one LEAP session.

## Session

MCP reserves the single client slot before it awaits the hello. MCP holds that `LEAPClient` for the viewer run.

| Event | MCP action |
| --- | --- |
| Handshake fails | Close that TCP session. Clear the slot. Leave listen up. |
| Handshake succeeds and the slot is free | Install this client and the Outleap wrappers in one step. |
| A second connection arrives while the slot is held | Disconnect the new connection. |
| The owning client shuts down | Clear only that session. Fail in-flight calls. |

`agent.py` returns to `origin/master`. The hello is decoded, enriched with process id and args, and written again. Later frames stay byte copies.

## Calls

Each MCP tool calls one Outleap wrapper. The wrapper sends one LEAP command. MCP returns the viewer reply. If no client is connected, the tool fails at once.

If a write was sent and no definitive reply arrives, MCP reports that the outcome is unknown. MCP does not send the write again.

## Panel target

Commands act on the default inventory floater. `LLFloaterSidePanelContainer::findPanel` with no key returns that floater. A folder opened with Open in new window is a typed inventory instance. LEAP does not drive that instance.

The reply names `single_folder_mode`, the single-folder root when that mode is on, the active tab, and the Combination half that owns the selection. List and gallery keep separate menus and separate selection. A hidden or unloaded target is rejected.

## Single-folder view, sort, and view mode

The default inventory floater starts in multi-folder view. `mSingleFolderMode` is false. List, Gallery, and Combination are hidden in that mode. `inventory.open_panel` opens the default floater. It does not enter or leave single-folder view.

Single-folder view is a panel mode. The floater view-mode button calls `onViewModeClick`, which sets the root from the current selection and calls `toggleViewMode`. LEAP enter and leave are one-way. They change mode only when the default floater is not already in the requested mode. LEAP does not call `newFolderWindow`.

LEAP `enterSingleFolder` takes optional `folder_id`. The listener passes a null `LLUUID` when `folder_id` is missing. `enterInventoryPanelSingleFolder` treats a null UUID as the `onViewModeClick` selection rule only when it enters from multi-folder view. LEAP `leaveSingleFolder` takes no folder argument.

| Tool | Rule |
| --- | --- |
| `inventory.enter_single_folder` | Enter single-folder view on the default floater. Optional `folder_id` sets the root. If the floater is in multi-folder view and `folder_id` is absent, use the same selection rule as `onViewModeClick`. If the floater is already in single-folder view and `folder_id` is present, set that root. If it is already in single-folder view and `folder_id` is absent, return the current state. |
| `inventory.leave_single_folder` | Leave single-folder view on the default floater. If the floater is already in multi-folder view, return the current state. |

`getInventoryPanelState` always reports `single_folder_mode`. When that flag is true, the reply holds `single_folder_root` and `view_mode`. `view_mode` is List, Gallery, or Combination. When `single_folder_mode` is false, the reply omits `view_mode` and `single_folder_root`.

Sort and view mode use the panel gear menu.

- Sort by Name and Sort by Most Recent are alternatives.
- Sort Folders Always by Name and Sort System Folders to Top are independent flags.
- Sort System Folders to Top is hidden in single-folder view.
- View mode is List, Gallery, or Combination. Those items appear in single-folder view.
- `inventory.set_view_mode` returns `rejected` while `single_folder_mode` is false. The agent enters single-folder view first.

The LEAP sort command takes desired values. The two flag items do not toggle through LEAP. A public panel adapter applies the change. `setSortBy` stays protected.

## Context menu

List inventory builds `menu_inventory.xml` and filters it with the folder-view menu prepare path. Gallery builds `menu_gallery_inventory.xml`. Gallery menu create needs the selected UUIDs set first. Combination uses the half that owns the selection.

`getContextActions` builds that live menu and returns stable action IDs scoped to the surface and submenu path, plus label, enabled, visible, and required arguments. Callback function and parameter stay private.

`invokeContextAction` rebuilds the menu, rechecks visible, enabled, and selection, then runs the same handler. An action that opens a confirm, a rename field, or another floater returns `awaiting_input` with a continuation ID bound to the original surface and UUIDs. An action with no wired completion path returns `unsupported`.

Adding a later command means wiring that completion path. Protocol, transport, and session stay unchanged.

## Named write tools

| Tool | Rule |
| --- | --- |
| `inventory.delete` | Run Delete on the current selection of the owning surface. Bind the original UUIDs. If a confirm opens, return `awaiting_input`. |
| `inventory.rename` | Start the surface rename path and supply the new name. Reply after the stored name matches. |
| `inventory.create_folder` | Run New Folder on the selected parent and supply the name. Wait for the create callback. Reply with the new folder UUID. |
| `inventory.move` | Use the same destination checks as paste. Move the bound selection into the named folder. Reply per target. |

List Delete confirm reads the live list selection unless the command binds the original UUIDs. The continuation rejects a stale confirm. Gallery confirm already captures UUIDs. Worn-item removal can finish in a later callback. The continuation reply waits for that finish.

Shipped `LLNotifications.respond` sends no reply. Firestorm adds a reply-bearing respond command. MCP exposes notification list and respond tools.

## Write reply

`LLEventAPI::Response` sends the reply when the object is destroyed. Async work keeps that `Response` alive until the viewer state for that request is known. A local parent match is the viewer model state after the command. The reply says so.

| Result | Meaning |
| --- | --- |
| `completed` | The viewer finished the action. The reply holds the current viewer state. |
| `rejected` | The target, selection, or enable check failed. No write ran. |
| `awaiting_input` | A confirm or field is open. The reply holds the continuation ID and the prompt. |
| `unsupported` | The menu item exists. This change has no completion path for it yet. |
| `stale` | The bound selection or surface no longer matches. |

## Session tools

| Tool | Rule |
| --- | --- |
| `session.login` | Call a public reply-bearing login entry. `FSPanelLogin::onClickConnect` stays private. Reply started or rejected. |
| `session.login_state` | Read `StartupState`. `getStateTable` returns enum names only. |
| `session.quit` | Call the File.Quit path, `userQuit`. If ConfirmQuit opens, return `awaiting_input`. Exit is proved when the LEAP session ends. |
| `session.apply_defaults` | Read live Autorespond and Unavailable. Set both on. Return both values. Do not toggle. |

## MCP tools

These names exist only in `inventory_mcp.py`:

- `inventory.open_panel`
- `inventory.get_ui_state`
- `inventory.get_items_info`
- `inventory.get_direct_descendants`
- `inventory.expand_folder`
- `inventory.collapse_folder`
- `inventory.set_filter`
- `inventory.set_sort`
- `inventory.enter_single_folder`
- `inventory.leave_single_folder`
- `inventory.set_view_mode`
- `inventory.select`
- `inventory.add_to_selection`
- `inventory.remove_from_selection`
- `inventory.get_context_actions`
- `inventory.invoke_context_action`
- `inventory.continue_action`
- `inventory.rename`
- `inventory.create_folder`
- `inventory.move`
- `inventory.delete`
- `inventory.resolve_link`
- `session.login`
- `session.login_state`
- `session.quit`
- `session.apply_defaults`
- `notification.list`
- `notification.respond`

## Firestorm C++ rename

The current Firestorm fork added MCP names to C++. The change removes them.

| Current fork name | Replacement |
| --- | --- |
| `llinventorymcpcontract.h` | Remove. Put bounds next to the LEAP listener if a bound is still needed. |
| `LLInventoryMCP` | Remove. |
| `getInventoryMCPState` | `getInventoryPanelState` |
| `setInventoryMCPExpansion` | `setInventoryPanelExpansion` |
| `setInventoryMCPSelection` | `setInventoryPanelSelection` |
| `setInventoryMCPFilter` | `setInventoryPanelFilter` |
| `setInventoryMCPSort` | `setInventoryPanelSort` |
| `setInventoryMCPViewMode` | `setInventoryPanelViewMode` |
| `ensureInventoryMCPObject` | `ensureInventoryPanelObject` |
| `renameInventoryMCPObject` | `renameInventoryPanelObject` |
| `createInventoryMCPFolder` | `createInventoryPanelFolder` |
| `moveInventoryMCPObject` | `moveInventoryPanelSelection` |
| `deleteInventoryMCPObject` | `deleteInventoryPanelSelection` |
| `mInventoryMCPStateVersion` | `mInventoryPanelStateVersion` |
| `mInventoryMCPPanelToken` | Remove, or rename with no MCP word. |
| `mInventoryMCPSessionID` | Remove, or rename with no MCP word. |

## Change list

### Unchanged

- `indra/llcommon/llleap.cpp`
- `src/outleap/protocol.py`
- `src/outleap/bridge.py`
- `src/outleap/scripts/agent.py` after restore to `origin/master`

### phoenix-firestorm

`llinventorylistener.h` and `.cpp`. Pump name stays `LLInventory`. Handler form is `void name(const LLSD& data)`.

- Keep shipped reads and `resolveLink`
- Change `getUIState`, `setFilter`, `setSort`, `setViewMode`, `getContextActions`
- Add `selectObjects`, `addToSelection`, `removeFromSelection`, `invokeContextAction`, `continueAction`, `moveObjects`, `deleteSelection`, `openPanel`, `enterSingleFolder`, `leaveSingleFolder`
- Remove `selectObject` and `deleteObject`

`llpanelmaininventory.h` and `.cpp`:

- `LLSD getInventoryPanelState(unsigned max_rows) const;` Always report `single_folder_mode`. Report `view_mode` and `single_folder_root` only in single-folder view.
- `bool setInventoryPanelExpansion(const LLUUID&, bool);`
- `bool setInventoryPanelSelection(const uuid_vec_t&);`
- `bool addInventoryPanelSelection(const uuid_vec_t&);`
- `bool removeInventoryPanelSelection(const uuid_vec_t&);`
- `void setInventoryPanelFilter(const std::string&);`
- `void setInventoryPanelSort(const LLSD& desired);`
- `bool enterInventoryPanelSingleFolder(const LLUUID& folder_id);` A null UUID uses the `onViewModeClick` selection rule only when entering from multi-folder view.
- `bool leaveInventoryPanelSingleFolder();`
- `bool setInventoryPanelViewMode(const std::string&);`
- `LLSD getInventoryPanelContextActions();`
- `LLSD invokeInventoryPanelAction(const std::string&, const LLSD&);`
- `LLSD continueInventoryPanelAction(const LLUUID&, const LLSD&);`
- `LLSD moveInventoryPanelSelection(const LLUUID& folder_id);`
- `LLSD deleteInventoryPanelSelection();`

Other Firestorm files:

- `llinventorypanel`: `LLMenuGL* prepareInventoryContextMenu();`
- `llfolderview`: menu prepare with no mouse event, or keep that work in the panel
- `llinventorygallery` and `llinventorygallerymenu`: set menu UUIDs, then `createMenu()`
- `llinventoryfunctions`: bind delete confirm to captured UUIDs
- `llappviewerlistener`: `void userQuit(const LLSD& event);`
- `fspanellogin` and `llpanelloginlistener`: public reply-bearing connect
- `llagentlistener`: `void applySessionDefaults(const LLSD& data);`
- `llnotificationslistener`: `void respondWithReply(const LLSD& params) const;`
- `llstartuplistener`: keep `postStartupState` and `StartupState`

### outleap

- `client.py`: `handle_message` ignores a reply whose future is done
- `api_wrappers.py`: LEAP wrappers for the listener and session ops. No MCP tool names
- `inventory_mcp.py`: newline JSON-RPC, raw `LEAPProtocol`, slot reserve before hello, stdin watch during a pending call, slot clear on `shutdown_event`
- Remove from MCP: `PrefixReader`, Content-Length frames, poll loops, mouse login, status toggles
- Tests: newline frames, wrapper signatures, late duplicate reply, viewer relaunch, MCP stop ends TCP and leaves the agent process up, a new MCP listen does not attach, stdin EOF during a call, selection change before delete confirm
- `README.md`: stdio MCP, start order, lifetime. After MCP stop, say that the agent process stays up until Firestorm exits.

## Current layer breaks

| Break | Required change |
| --- | --- |
| MCP uses Content-Length frames | Use newline-delimited JSON-RPC on stdio. |
| MCP peeks the first TCP byte and wraps `PrefixReader` | Pass the raw stream to `LEAPProtocol`. |
| `agent.py` redials and swallows stream errors | Restore `origin/master`. |
| MCP polls inventory after a write | Call the Outleap wrapper once. Return the viewer reply. |
| Write handlers reply before create and rename finish | Send the LEAP reply after the viewer inventory state is updated. |
| Delete removes one empty folder | Run context menu Delete on the current selection. |
| `getContextActions` returns a fixed five-item list | Read the live panel context menu. |
| Firestorm C++ uses MCP names | Use LEAP and inventory panel names. |
| `set_view_mode` rejects in multi-folder view, and no tool enters single-folder view | Add enter and leave single-folder tools on the default floater. Report `single_folder_mode`. |
| Lifetime text omits the agent process after MCP stop | State that MCP stop ends TCP, the agent process stays up, and the agent dies when Firestorm exits. |

## Out of scope

MCP restart while Firestorm stays up needs a new agent rule. Stock `agent.py` stays alive after MCP stop and does not dial again. That work stays out of this change.

Open in new window stays out of this change. That path opens a typed inventory floater. LEAP drives the default inventory floater.

A later menu command stays `unsupported` until its completion path is wired. The list and invoke path is the extension point.
