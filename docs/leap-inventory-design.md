# LEAP inventory design

This file is the design plan for inventory control of Firestorm through LEAP, and for the MCP server that calls that LEAP surface.

MCP intent stays the goal. An agent manages inventory and session without desktop clicks. This plan replaces the earlier plan.

## Purpose

An agent uses MCP tools. Those tools call Outleap. Outleap sends LEAP commands. Firestorm runs the command on the existing viewer path and returns one LEAP reply.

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

## Constraint

This code may later be contributed. Fork updates must stay cheap.

- Change core viewer code as little as possible.
- A core change needs a stated reason.
- LEAP listener code may grow when the change is additive.
- Shared user paths stay as they are: Delete confirm, right-click, paste, create, rename, login button body.
- MCP tools do the job an agent needs. Complexity stays in the layer that already owns it.

## Verdict

The MCP intent can be met with additive LEAP work and a short list of small viewer adapters.

The current Firestorm ops branch fails the constraint. It rewrites list Delete confirm, changes right-click menu prepare, and runs move, create, and gallery rename through model writes.

## Layers

| Layer | Owns | Leaves alone |
| --- | --- | --- |
| Firestorm viewer | Panel, menus, confirms, inventory mutation | LEAP, MCP |
| Firestorm LEAP listeners | New pumps, replies, waits, continuations | Viewer policy |
| LEAP protocol | `length:payload` frames, `pump` and `data` | Inventory policy |
| Outleap | Frame read and write, `reqid`, typed wrappers | MCP tool names, viewer rules |
| `outleap-agent` | Byte copy between viewer stdio and TCP 9063 | MCP, redial |
| MCP | Stdio JSON-RPC, tool schemas, one LEAP session | LEAP framing, inventory rules |
| Supergateway | HTTP transit to the MCP stdio child | LEAP, inventory policy |

Firestorm C++ has no MCP types, files, or method names.

## LEAP protocol

`indra/llcommon/llleap.cpp` stays unchanged.

Firestorm writes binary LLSD frames. Outleap writes notation LLSD. Each request that expects a reply carries `reply` and `reqid`. Each request returns one result. A continuation is a new request.

`LEAPClient` matches the future by `reqid`. If that future is already done, Outleap ignores the late reply.

## MCP transport

MCP reads and writes newline-delimited UTF-8 JSON-RPC on stdio. Supergateway accepts HTTP and talks stdio to this process.

## MCP tools

MCP tools stay at agent grain. One tool call is one Outleap wrapper call. MCP returns the viewer reply. After a write, MCP returns that one reply. A failed write stays failed.

| Tool | Role |
| --- | --- |
| `inventory.open_panel` | Open the default inventory floater. |
| `inventory.get_ui_state` | Bounded panel state. |
| `inventory.get_items_info` | Model info for given UUIDs. |
| `inventory.get_direct_descendants` | Direct children of one folder. |
| `inventory.expand_folder` | Expand one folder. |
| `inventory.collapse_folder` | Collapse one folder. |
| `inventory.set_filter` | Set the panel filter. |
| `inventory.set_sort` | Set sort flags to the requested values. |
| `inventory.enter_single_folder` | Enter single-folder view. Optional `folder_id`. |
| `inventory.leave_single_folder` | Leave single-folder view. |
| `inventory.set_view_mode` | Set List, Gallery, or Combination. Rejected in multi-folder view. |
| `inventory.select` | Replace selection. |
| `inventory.add_to_selection` | Add to selection. |
| `inventory.remove_from_selection` | Remove from selection. |
| `inventory.get_context_actions` | List the live menu for the current surface. |
| `inventory.invoke_context_action` | Run one live menu item. |
| `inventory.continue_action` | Answer a prompt owned by an inventory command. |
| `inventory.rename` | Named shortcut. Supply the new name. |
| `inventory.create_folder` | Named shortcut. Supply the folder name. |
| `inventory.move` | Named shortcut. Supply the destination folder. |
| `inventory.delete` | Named shortcut. Delete the current selection. |
| `inventory.resolve_link` | Resolve one inventory link. |
| `session.login` | Start login from the Firestorm login panel. |
| `session.login_state` | Read `StartupState`. |
| `session.wait_ready` | Wait until the viewer reports `STATE_STARTED`. |
| `session.quit` | Run File Quit. |
| `session.continue_quit` | Answer `ConfirmQuit`. |
| `session.apply_defaults` | Set Autorespond and Unavailable on. Return both values. |
| `notification.list` | List visible notifications. |
| `notification.respond` | Answer a standalone notification. |

Named write tools save agent tokens. They still run the same viewer path as the matching menu command.

`session.wait_ready` is one viewer wait on `StartupState`.

Quit confirm uses `session.continue_quit`. Inventory confirms use `inventory.continue_action`. `notification.respond` stays for prompts that those two tools do not own.

## Write reply

| Result | Meaning |
| --- | --- |
| `completed` | The viewer finished the action. The reply holds the observed local state. |
| `dispatched` | The menu handler ran. That action has no completion signal. |
| `rejected` | The target, selection, or enable check failed. No write ran. |
| `awaiting_input` | A confirm or field is open. The reply holds the continuation ID and the prompt. |
| `unsupported` | The menu item exists. This change has no completion path for it yet. |
| `stale` | The bound selection, surface, or prompt no longer matches. |

If a write was sent and no definitive reply arrives, MCP reports that the outcome is unknown.

The viewer owns waits. A wait has a deadline. The MCP deadline is longer than the viewer deadline, so MCP can return the viewer result.

## Panel target

Commands act on the default inventory floater. A folder opened with Open in new window is a typed inventory instance. LEAP does not drive that instance.

List and gallery keep separate menus and separate selection. Combination reports both halves. A command that needs one surface takes an explicit surface when the target is ambiguous.

## Existing viewer paths

LEAP calls these existing paths and uses their rules.

| Need | Existing path |
| --- | --- |
| Open panel | `LLFloaterReg::showInstance("inventory")` |
| Filter | `LLPanelMainInventory::onFilterEdit` |
| Sort | Public `doCustomAction` for `sort_by_name`, `sort_by_recent`, `sort_folders_by_name`, `sort_system_folders_to_top`. Read current flags first. Call a flag command only when the value must change, because those two flag commands toggle. |
| View mode | Public `setViewMode` |
| Single-folder | Public `onViewModeClick`, `toggleViewMode`, `setSingleFolderViewRoot` |
| Expand | `LLFolderViewFolder::setOpen` |
| List selection | Folder view selection. `LLInventoryPanel::clearSelection` clears a deferred request only. |
| Gallery selection | Public gallery select methods |
| List actions | Public `LLInventoryPanel::doToSelected` |
| Gallery actions | Public gallery `cut`, `paste`, `deleteSelection`, `doCreate`, and menu `doToSelected` after UUIDs are set |
| Delete | List: `doToSelected("delete")`. Gallery: `deleteSelection`. Confirm stays on the shipped callback, which calls `removeSelectedItems`. |
| Move | Native Cut, then native Paste on the destination. Paste already runs marketplace, outfit, stock, and RLVa checks. |
| Create folder | Native New Folder. The viewer creates the default name. LEAP then runs native rename when the tool supplied a name. |
| List rename | Select the row. Call public `LLFolderViewItem::rename`. That is the same commit `finishRenamingItem` uses. |
| Gallery rename | Start gallery Rename. Answer `RenameItem` with `new_name`. |
| Quit | Public `userQuit` |
| Autorespond and Unavailable | Public `gAgent` methods |
| Startup | Public `LLStartUp::getStartupState` |

`move_items_to_folder` and raw `changeItemParent` skip paste checks. LEAP move uses Cut and Paste.

## Context menu

List and invoke read a menu built for the current selection. `handleRightMouseDown` keeps its current order.

List: build a temporary menu from the same XML, then run the existing option pass. `updateMenuOptions` is private on the fork base. The smallest change is to make that existing method public. Right-click keeps its current order: focus, child hit test, menu build, selection adjust, one option pass, show.

Gallery: `createMenu` is public. `mUUIDs` is protected on `LLListContextMenu`. The smallest change is a public setter, or a disposable menu object that can set those UUIDs. The live mouse menu object stays untouched.

Invoke rebuilds the menu, rechecks visible, enabled, and selection, then calls the native commit once. A later enabled menu item can dispatch without a new MCP tool.

## Core viewer changes that remain

Each item is a visibility or entry change. Each item leaves the user path in place.

1. `FSPanelLogin`: public entry that calls private `onClickConnect`, and listener lifetime on that panel. Firestorm login uses `FSPanelLogin`. Linden `LLPanelLogin` is compiled out. Justification: LEAP cannot click Connect while that method stays private.
2. `LLFolderView::updateMenuOptions`: make the existing method public. Justification: LEAP must refresh a temporary menu with the same option pass the right-click path uses.
3. Gallery menu UUID setter, or a disposable gallery menu. Justification: gallery `createMenu` needs the selected UUIDs, and `show` also pops the menu.
4. Reply-bearing LEAP commands on existing listeners. Justification: shipped `LLNotifications.respond` sends no reply. Session wait and quit need a reply.

No change to `llinventoryfunctions.cpp` Delete confirm is justified.
No rewrite of `handleRightMouseDown` is justified.
No Combination selection field in existing selection callbacks is justified.
No new paste checker is justified.
No change to `menu_create_inventory_item` is required for named create. Create then rename uses existing paths.

## Session

- Login uses credentials already set in Firestorm. The public login entry calls `onClickConnect` only in `STATE_LOGIN_WAIT`.
- `session.wait_ready` is a viewer wait on `StartupState`.
- Quit calls `userQuit`. If `ConfirmQuit` opens, the reply is `awaiting_input`.
- Defaults read live Autorespond and Unavailable, set both on, and return both values.

## Process lifetime

Four processes take part: Supergateway, MCP, Firestorm, and `outleap-agent`.

MCP listens on TCP 9063 before Firestorm starts. Stock `outleap-agent` dials once.

Close Firestorm while MCP stays up. The agent child dies. MCP clears that client and keeps listen. The next Firestorm run can connect.

Close MCP while Firestorm stays up. TCP ends. Stock `agent.py` stays alive because viewer stdin stays open. The agent does not dial again. Start Firestorm again after MCP listens.

`agent.py`, `protocol.py`, and `bridge.py` stay at `origin/master`.

## Current PR discard list

Restore these shared paths to the fork base:

- `llinventoryfunctions.cpp` and `.h` Delete confirm
- `llfolderview.cpp` right-click order
- Combination selection callbacks
- Direct model writes for move, create, and gallery rename
- Copied `onViewModeClick` logic
- Panel-owned second menu dispatcher
- MCP names already removed from C++ stay removed

Keep additive listener work, Outleap newline MCP, one LEAP session, typed wrappers, late-reply ignore, and stock `agent.py`.

## Concerns

- List Delete confirm still reads the live selection when a person answers the prompt in the viewer. LEAP can recheck selection before it answers that prompt. Guarding a human answer needs a core confirm change. This plan leaves that out.
- Cut and Paste use the viewer clipboard and can change selection. Paste can finish in part. A named move reports the parents that changed. The result is the local viewer state after paste.
- Native New Folder creates the default name. Named create then renames. If create succeeds and rename fails, the reply reports that state.
- A menu read can start an inventory fetch. The first list can be incomplete.
- An invoked action can open a floater or picker. Invoke can dispatch that action. The extra UI stays outside this change.
- Gallery has no expand or collapse. Those tools apply to the list tree.
- Some native paths have no server completion signal. The reply reports local viewer state.
- Saved credentials cover normal login. First-time credential entry is outside `session.login`.
- Shipped `getDirectDescendants` reads local arrays. An empty reply can mean the folder is still loading. The bounded children read must say when the folder is still loading.
- After MCP stop, stock `outleap-agent` stays up and does not dial again. A new MCP listen needs a new Firestorm start.
- `doCustomAction` sort flag commands toggle. LEAP must read current flags before it calls them.

## Implementation order

1. Restore Delete confirm and right-click behaviour. Keep LEAP framing and stock agent behaviour.
2. Open the default panel and read names and children through LEAP, Outleap, and MCP.
3. Add UI state, filter, sort, selection, expand, view mode, and single-folder enter and leave by calling existing public methods.
4. Add temporary menu list, then native menu invoke.
5. Add named writes on those native paths, with guarded continuations.
6. Add login, viewer wait for ready, defaults, and quit.

Each viewer adapter stays small enough to review on its own.
