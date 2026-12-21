# LEAP inventory design

This file is the design plan for inventory control of Firestorm through LEAP, and for the MCP server that calls that LEAP surface.

MCP intent stays the goal. An agent manages inventory and session without desktop clicks. This plan replaces the earlier plan.

## Purpose

An agent uses MCP tools. Those tools call Outleap. Outleap sends LEAP commands. Firestorm drives the real viewer UI and returns one LEAP reply.

The caller supplies inventory IDs, names, and a surface. The caller never supplies screen coordinates. The viewer finds the live widget and opens the same menu a click would open.

The agent can:

- open the inventory panel
- read names and children
- expand and collapse folders
- set the filter
- set sort
- enter and leave single-folder view
- set view mode
- set, add, and remove selection
- use the Inventory, Recent, Worn, and Favorites tabs
- filter the active tab
- rename, create a folder, move, and delete
- copy, cut, paste, and paste as link
- create a link in a destination folder
- protect and unprotect a folder
- inspect modify, copy, and transfer permissions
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

The MCP intent can be met by driving the real viewer UI and adding a short list of small adapters.

LEAP opens the real context menu, gear menu, or Add menu, reads that live menu, and commits the real item.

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
| `inventory.get_ui_state` | Bounded live UI state: panel, selection, rows, open menu, rename editor, prompts. |
| `inventory.get_items_info` | Model info for given UUIDs. |
| `inventory.get_direct_descendants` | Direct children of one folder. |
| `inventory.expand_folder` | Expand one folder. |
| `inventory.collapse_folder` | Collapse one folder. |
| `inventory.set_filter` | Set the filter on the active inventory tab. |
| `inventory.set_tab` | Select Inventory, Recent, Worn, or Favorites. Show a hidden tab first. |
| `inventory.get_load_state` | Report folder load and whole-inventory fetch state. |
| `inventory.set_sort` | Set sort flags to the requested values. |
| `inventory.enter_single_folder` | Enter single-folder view. Optional `folder_id`. |
| `inventory.leave_single_folder` | Leave single-folder view. |
| `inventory.set_view_mode` | Set List, Gallery, or Combination. Rejected in multi-folder view. |
| `inventory.select` | Replace selection. |
| `inventory.add_to_selection` | Add to selection. |
| `inventory.remove_from_selection` | Remove from selection. |
| `inventory.open_menu` | Open the real context, gear, or Add menu for the current selection. |
| `inventory.get_context_actions` | Read the open real menu. |
| `inventory.invoke_context_action` | Commit one item on the open real menu. |
| `inventory.close_menu` | Close the open menu. |
| `inventory.continue_action` | Answer a prompt owned by an inventory command. |
| `inventory.rename` | Named shortcut. Supply the new name. |
| `inventory.create_folder` | Named shortcut. Supply the folder name. |
| `inventory.move` | Named shortcut. Supply the destination folder. |
| `inventory.delete` | Named shortcut. Delete the current selection. |
| `inventory.copy` | Named shortcut. Commit Copy on the current selection. |
| `inventory.cut` | Named shortcut. Commit Cut on the current selection. |
| `inventory.paste` | Named shortcut. Commit Paste into the destination folder. |
| `inventory.paste_link` | Named shortcut. Commit Paste As Link into the destination folder. |
| `inventory.create_link` | Named shortcut. Copy the source, then Paste As Link into the destination. |
| `inventory.protect` | Named shortcut. Commit Protect on a list folder. |
| `inventory.unprotect` | Named shortcut. Commit Unprotect on a list folder. |
| `inventory.get_permissions` | Read modify, copy, and transfer flags. No UI change. |
| `inventory.resolve_link` | Resolve one inventory link. |
| `session.login` | Start login from the Firestorm login panel. |
| `session.login_state` | Read `StartupState`. |
| `session.wait_ready` | Wait until the viewer reports `STATE_STARTED`. |
| `session.quit` | Run File Quit. |
| `session.continue_quit` | Answer `ConfirmQuit`. |
| `session.apply_defaults` | Set Autorespond and Unavailable on. Return both values. |
| `notification.list` | List visible notifications. |
| `notification.respond` | Answer a standalone notification. |

Named write tools save agent tokens. They open the real menu, commit the matching item, and answer the prompt that click would open.

Open, read, commit, and observe are separate steps. `get_context_actions` reads the menu that is open. Invoke commits that same menu. If the menu or selection changed, the reply is `stale`.

`session.wait_ready` is one viewer wait on `StartupState`.

Quit confirm uses `session.continue_quit`. Inventory confirms use `inventory.continue_action`. `notification.respond` stays for prompts that those two tools do not own.

## Write reply

| Result | Meaning |
| --- | --- |
| `completed` | The viewer finished the action. The reply holds the observed local state. |
| `completed_partial` | The action ran. Some items may be missing or still moving. The reply tells the caller to inspect the result. |
| `incomplete` | The list or menu was read. The folder or inventory is still loading. The reply tells the caller to inspect load state. |
| `dispatched` | The menu handler ran. That action has no completion signal. |
| `rejected` | The target, selection, or enable check failed. No write ran. |
| `awaiting_input` | A confirm or field is open. The reply holds the continuation ID and the prompt. |
| `unsupported` | The menu item exists. This change has no completion path for it yet. |
| `stale` | The bound selection, surface, or prompt no longer matches. |

If a write was sent and no definitive reply arrives, MCP reports that the outcome is unknown.

MCP returns the viewer result and the inspect message. For paste, the message is: Paste complete but may be partial, inspect results to check outcome. For a list or menu read while load is unfinished, the message is: List may be incomplete, inspect load state.

`inventory.get_load_state` takes an optional `folder_id`. With a folder, it reports that folder complete flag, server descendent count, and viewer descendent count. Without a folder, it reports whole-inventory fetch state. The caller uses this to know whether all elements are loaded.

The viewer owns waits. A wait has a deadline. The MCP deadline is longer than the viewer deadline, so MCP can return the viewer result.

## Panel target

Commands act on the default inventory floater. Scope is user Inventory. Library is out of scope.

The default floater has Inventory, Recent, Worn, and Favorites tabs. Recent and Worn can be hidden by settings. `inventory.set_tab` shows a hidden tab through the real gear menu, then selects it.

`inventory.set_filter` filters the active tab. Recent and Worn keep their own tab rules. Filter still applies on those tabs.

A folder opened with Open in new window is a typed inventory instance. LEAP does not drive that instance.

List and gallery keep separate menus and separate selection. Combination reports both halves. A command that needs one surface takes an explicit surface when the target is ambiguous.

## Existing viewer paths

LEAP calls these existing paths and uses their rules.

| Need | Existing path |
| --- | --- |
| Open panel | `LLFloaterReg::showInstance("inventory")` |
| Filter | `LLPanelMainInventory::onFilterEdit` on the active tab. |
| Tabs | Public `LLTabContainer::selectTabByName` on `inventory filter tabs`. Names: `All Items`, `Recent Items`, `Worn Items`, `Favorites`. |
| Show a hidden tab | Commit the real gear item that shows Recent, Worn, or Favorites. |
| Folder load | `LLInventoryModel::isCategoryComplete` and `fetchDescendentsOf`. |
| Whole inventory load | `LLInventoryModelBackgroundFetch::isEverythingFetched` and `folderFetchActive`. |
| Sort | Open the real gear menu and commit the matching sort item. Read current flags first. Call a flag item only when the value must change, because those two flag items toggle. |
| View mode | Public `setViewMode` |
| Single-folder | Public `onViewModeClick`, `toggleViewMode`, `setSingleFolderViewRoot` |
| Expand | `LLFolderViewFolder::setOpen` |
| List selection | Folder view selection. `LLInventoryPanel::clearSelection` clears a deferred request only. |
| Gallery selection | Public gallery select methods |
| List actions | Open the real list menu, then commit the live item. That item already calls `LLInventoryPanel::doToSelected`. |
| Gallery actions | Open the real gallery menu, then commit the live item. That item already calls gallery menu `doToSelected`. |
| Open list menu | Select the row, scroll it into view, then call public `LLFolderView::handleRightMouseDown` at a point inside that row. The viewer computes the point. |
| Open gallery menu | Select the tile, then call public `LLInventoryGalleryItem::handleRightMouseDown`. Empty gallery uses the gallery background handler. |
| Open gear or Add menu | Gear: public `LLMenuButton::handleKeyHere(KEY_RETURN)`. Add: commit `add_btn`, which opens `menu_inventory_add.xml`. |
| Read open menu | `LLMenuHolderGL::getVisibleMenu`. Walk the live items. |
| Commit menu item | Live `LLMenuItemGL::onCommit`. A branch item opens its submenu. |
| Delete | Commit the real Delete item. Confirm stays on the shipped callback, which calls `removeSelectedItems`. |
| Move | Commit Cut on the source menu, then Paste on the destination menu. Paste already runs marketplace, outfit, stock, and RLVa checks. |
| Create folder | Commit New Folder on the real Add or context menu. The viewer creates the default name and opens the list renamer when that is the user path. LEAP then fills that editor when the tool supplied a name. |
| List rename | Commit Rename. Fill the live `ren` editor. Call public `finishRenamingItem`. |
| Gallery rename | Commit Rename. Answer the live `RenameItem` prompt with `new_name`. |
| Copy and Cut | Commit the real Copy or Cut item. The viewer clipboard holds the UUIDs. |
| Paste | Select the destination folder, open its real menu, commit Paste. |
| Paste As Link | Select the destination folder, open its real menu, commit Paste As Link. The viewer already checks linkable type, library, and protected folder type. |
| Create link | Commit Copy on the source, then Paste As Link on the destination. |
| Protect and Unprotect | List folder menu items `ProtectFolder` and `UnprotectFolder`. Those items write `FSProtectedFolders`. |
| Inspect permissions | Read `LLViewerInventoryItem::getPermissions`. Report the same owner, anyone, group, and next-owner flags the Properties floater shows. |
| Inspect folder protect | Read `LLInventoryModel::getProtectedCategories`. |
| Quit | Public `userQuit` |
| Autorespond and Unavailable | Public `gAgent` methods |
| Startup | Public `LLStartUp::getStartupState` |

`move_items_to_folder` and raw `changeItemParent` skip paste checks. LEAP move uses Cut and Paste.

## Real UI drive

LEAP drives the same controls a user clicks.

1. Select the target by UUID.
2. Scroll that row or tile into view.
3. Open the real menu through the existing handler.
4. Read the visible menu.
5. Commit the named item.
6. Read the UI again: menu closed, editor open, or prompt open.

The caller never sends x or y. The viewer uses the selected widget rect.

`handleRightMouseDown` stays on the fork order: focus, child hit test, menu build, selection adjust, one option pass, show. Restore that order from the current ops branch.

If the real UI will not open a menu, or the item is disabled, the reply says so.

## UI observation

The caller must see what the UI is doing. `inventory.get_ui_state` returns a bounded live snapshot:

- inventory floater visible
- visible tabs, active tab, filter on that tab, sort
- folder load and whole-inventory fetch state
- single-folder mode, view mode, single-folder root
- list selection and gallery selection, reported apart in Combination
- bounded visible rows, with loading and truncated flags
- open menu, submenu, item IDs, labels, enabled and checked state
- list rename editor: open or closed, target UUID, current text
- visible notifications: UUID, name, message, buttons, fields
- inventory clipboard: UUIDs and cut or copy mode
- folder protect flag for listed folders

`notification.list` remains the full prompt read. Session tools report login panel state, `StartupState`, Autorespond, and Unavailable. Credentials stay out of every reply.

If a command opens a floater, picker, or second inventory window, the next `get_ui_state` names that window. This change drives the default inventory floater. It reports the other windows so the caller can see them.

## Core viewer changes that remain

Each item is a visibility or entry change. Each item leaves the user path in place.

1. `FSPanelLogin`: public entry that calls private `onClickConnect`, and listener lifetime on that panel. Firestorm login uses `FSPanelLogin`. Linden `LLPanelLogin` is compiled out. Justification: LEAP cannot click Connect while that method stays private.
2. `LLFolderView` rename editor accessors: read `mRenameItem` and `mRenamer` text, and set the editor text before `finishRenamingItem`. Justification: current selection does not prove which row the editor will commit, and the editor fields are protected.
3. Reply-bearing LEAP commands on existing listeners. Justification: shipped `LLNotifications.respond` sends no reply. Session wait and quit need a reply.

Menu open uses existing public handlers. `updateMenuOptions` stays private. Gallery menu UUIDs stay inside `LLListContextMenu::show`.

No change to `llinventoryfunctions.cpp` Delete confirm is justified.
No rewrite of `handleRightMouseDown` is justified.
No Combination selection field in existing selection callbacks is justified.
No new paste checker is justified.
Menu list and invoke use the visible menu.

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
- Hidden or temporary menu builders
- MCP names already removed from C++ stay removed

Keep additive listener work, Outleap newline MCP, one LEAP session, typed wrappers, late-reply ignore, and stock `agent.py`.

## Concerns

- List Delete confirm still reads the live selection when a person answers the prompt in the viewer. LEAP can recheck selection before it answers that prompt. Guarding a human answer needs a core confirm change. This plan leaves that out.
- Cut and Paste use the viewer clipboard and can change selection. Paste can finish in part. The paste, paste-link, create-link, and move replies use `completed_partial` and say: Paste complete but may be partial, inspect results to check outcome. The reply also holds the clipboard UUIDs and the destination children the viewer can see now.
- Native New Folder creates the default name and may open the list renamer. Named create fills that editor when it is open. If create succeeds and rename fails, the reply reports that state.
- Opening a real menu or reading children can start an inventory fetch. The first list can be incomplete. The reply uses `incomplete` and says: List may be incomplete, inspect load state. `inventory.get_load_state` and `inventory.get_ui_state` report `isCategoryComplete`, fetch active, and `isEverythingFetched`.
- An invoked action can open a floater or picker. The next UI state read names that window. This change does not drive that extra window.
- Driving `handleRightMouseDown` needs the target row in view. If the row cannot be brought into view, the reply is `rejected`.
- Gallery has no expand or collapse. Those tools apply to the list tree on the active tab.
- Library is out of scope.
- Some native paths have no server completion signal. The reply reports local viewer state.
- Saved credentials cover normal login. First-time credential entry is outside `session.login`.
- Shipped `getDirectDescendants` reads local arrays. An empty reply can mean the folder is still loading. The bounded children read must say when the folder is still loading, and must use `incomplete` until `isCategoryComplete` is true.
- After MCP stop, stock `outleap-agent` stays up and does not dial again. A new MCP listen needs a new Firestorm start.
- Gear sort flag items toggle. LEAP must read current flags before it commits them.
- Protect and Unprotect exist on the list folder menu. The gallery menu has no Protect item. A gallery protect request is `rejected` unless the caller first leaves gallery or uses the list surface.
- Firestorm Protect applies to folders. Items have no Protect menu. Item modify, copy, and transfer come from `inventory.get_permissions`.
- Paste As Link stays disabled when the clipboard type cannot link, the source is Library, or the destination is a protected folder type.
- `inventory.get_permissions` reads local model permissions. If the item is still loading, the reply says so.
- Copy Name, Copy UUID, Find Original, Find All Links, and Replace Links stay on the generic menu invoke path.

## Implementation order

1. Restore Delete confirm and right-click behaviour. Keep LEAP framing and stock agent behaviour.
2. Open the default panel and read names and children through LEAP, Outleap, and MCP.
3. Add UI state, tabs, filter, sort, selection, expand, view mode, single-folder enter and leave, and load state by calling existing public methods.
4. Open the real menus, read the visible menu, then commit a live item.
5. Add named writes through those real menu items, with guarded continuations. Include copy, cut, paste, paste as link, create link, protect, and unprotect.
6. Add `inventory.get_permissions` and folder protect reads.
7. Expose live UI state: tabs, filter, load state, open menu, rename editor, clipboard, and prompts.
8. Add login, viewer wait for ready, defaults, and quit.

Each viewer adapter stays small enough to review on its own.
