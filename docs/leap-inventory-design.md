# LEAP inventory design

This file is the design plan for inventory control of Firestorm through LEAP, and for the MCP server that calls that LEAP surface.

MCP intent stays the goal. An agent manages inventory and session without desktop clicks. This plan replaces the earlier plan.

## Purpose

An agent uses MCP tools. Those tools call Outleap. Outleap sends LEAP commands. Firestorm drives the real viewer UI and returns one LEAP reply.

The caller supplies inventory IDs and names. The caller never supplies screen coordinates. The viewer finds the live list row and opens the same menu a click would open.

The agent can:

- open the inventory panel
- read the user Inventory root, names, and children
- expand and collapse folders
- set the filter
- set sort
- set, add, and remove selection
- use the Inventory, Recent, Worn, and Favorites tabs
- filter the active tab
- rename, create a folder, and delete
- copy, cut, paste, and paste as link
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

The current Firestorm ops branch fails the constraint. It rewrites list Delete confirm, changes right-click menu prepare, and runs move, create, and rename through model writes.

## Layers

| Layer | Owns | Leaves alone |
| --- | --- | --- |
| Firestorm viewer | Panel, menus, confirms, inventory mutation | LEAP, MCP |
| Firestorm LEAP listeners | New pumps, replies, one observation, continuations | Viewer policy |
| LEAP protocol | `length:payload` frames, `pump` and `data` | Inventory policy |
| Outleap | Frame read and write, `reqid`, typed wrappers | MCP tool names, viewer rules |
| `outleap-agent` | Handshake edit, then byte copy between viewer stdio and TCP 9063 | MCP, redial |
| MCP | Stdio JSON-RPC, tool schemas, one LEAP session | LEAP framing, inventory rules |
| Supergateway | HTTP transit to the MCP stdio child | LEAP, inventory policy |

Firestorm C++ has no MCP types, files, or method names.

## LEAP protocol

`indra/llcommon/llleap.cpp` stays unchanged.

Firestorm writes binary LLSD frames. Outleap writes notation LLSD. Each request that expects a reply carries `reply` and `reqid`. Each request returns one result. A continuation is a new request.

`LEAPClient` matches the future by `reqid`. If that future is already done, Outleap ignores the late reply.

## MCP transport

MCP reads and writes newline-delimited UTF-8 JSON-RPC on stdio. Supergateway accepts HTTP and talks stdio to this process.

MCP maps viewer results to one JSON-RPC result or error. `awaiting_input`, `incomplete`, `completed_partial`, `dispatched`, `stale`, and transport loss stay distinct. One tool call is one request. A continuation is a later tool call.

## MCP tools

MCP tools stay at agent grain. One tool call is one Outleap wrapper call. MCP returns the viewer reply. After a write, MCP returns that one reply. A failed write stays failed. MCP never retries a write whose outcome is unknown.

| Tool | Role |
| --- | --- |
| `inventory.open_panel` | Open the default inventory floater. Leave single-folder view if that view is on. |
| `inventory.get_ui_state` | Bounded live UI state: panel, tab, filter, selection, rows, open menu, rename editor, prompts. |
| `inventory.get_root` | Return the user Inventory root UUID. |
| `inventory.get_items_info` | Model info for given user-Inventory UUIDs. |
| `inventory.get_direct_descendants` | Bounded direct children of one user-Inventory folder. |
| `inventory.expand_folder` | Expand one folder. |
| `inventory.collapse_folder` | Collapse one folder. |
| `inventory.set_filter` | Set the filter on the active inventory tab. Return the filter the viewer kept. |
| `inventory.set_tab` | Select Inventory, Recent, Worn, or Favorites. Show a hidden tab first. |
| `inventory.get_load_state` | Report folder completeness, item readiness, and user-inventory fetch progress. |
| `inventory.set_sort` | Set sort flags to the requested values. |
| `inventory.select` | Replace selection. Return the selection the viewer kept. |
| `inventory.add_to_selection` | Add to selection. Return the selection the viewer kept. |
| `inventory.remove_from_selection` | Remove from selection. Return the selection the viewer kept. |
| `inventory.open_menu` | Open the real context, gear, or Add menu for the current selection. Return a menu token. |
| `inventory.get_context_actions` | Read the open real menu bound to that token. |
| `inventory.invoke_context_action` | Commit one enabled item on that bound menu. |
| `inventory.close_menu` | Close the open menu. |
| `inventory.continue_action` | Answer a prompt owned by an inventory command. |
| `inventory.rename` | Named shortcut. Supply the new name. |
| `inventory.create_folder` | Named shortcut. Supply the folder name. Optional destination folder. |
| `inventory.delete` | Named shortcut. Delete the current selection. |
| `inventory.copy` | Named shortcut. Commit Copy on the current selection. |
| `inventory.cut` | Named shortcut. Commit Cut on the current selection. |
| `inventory.paste` | Named shortcut. Commit Paste into the destination folder. |
| `inventory.paste_link` | Named shortcut. Commit Paste As Link into the destination folder. |
| `inventory.protect` | Named shortcut. Commit Protect on a folder. |
| `inventory.unprotect` | Named shortcut. Commit Unprotect on a folder. |
| `inventory.get_permissions` | Read modify, copy, and transfer flags. No UI change. |
| `inventory.resolve_link` | Resolve one inventory link. |
| `session.login` | Commit the live Log In button. |
| `session.login_state` | Read `StartupState`. |
| `session.wait_ready` | Wait until the viewer reports `STATE_STARTED`. |
| `session.quit` | Run File Quit. |
| `session.continue_quit` | Answer `ConfirmQuit`. |
| `session.apply_defaults` | Set Autorespond and Unavailable on. Return both values. |
| `notification.list` | List visible notifications. |
| `notification.respond` | Answer a standalone notification. Refuse a prompt owned by inventory or quit. |

Named write tools save agent tokens. They open the real menu and commit the matching item. If that click opens a prompt, the reply is `awaiting_input` unless the same call already supplied that prompt's answer.

Open, read, commit, and observe are separate steps. `get_context_actions` reads the menu bound to the token. Invoke commits that same menu. If the menu, tab, or selection changed, the reply is `stale`.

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
| `unsupported` | The menu item exists. This change has no completion path for it yet, or the item is out of user Inventory scope. |
| `stale` | The bound selection, tab, menu, or prompt no longer matches. |

If a write times out, or LEAP disconnects after the write is sent, MCP reports that the outcome is unknown. If the client cancels after the write is sent, MCP sends no reply. MCP does not retry that write.

MCP returns the viewer result and the inspect message. Use `completed_partial` only when the viewer observed a write that may be partial. The message is: Paste complete but may be partial, inspect results to check outcome. For a list or menu read while load is unfinished, the message is: List may be incomplete, inspect load state.

A paste reply holds the destination UUID, the source UUIDs, the clipboard mode, any observed matches, and a load or truncated flag.

The viewer observes the live UI once and returns. A row or panel that is not ready returns `rejected` with reason `not ready`. The caller retries that command. `session.wait_ready` remains the named startup wait.

## Scope

Commands act on the default inventory floater. Scope is user Inventory. Library is out of scope.

LEAP checks user-root ancestry for requested UUIDs, selected rows, clipboard entries, destinations, and resolved link targets. The same check applies to results and generic invoke.

Shipped `getItemsInfo` and `getDirectDescendants` stay as they are. New scoped reads reject a Library UUID.

The gear menu can show Show Library. LEAP reports that item. Invoke of Show Library returns `unsupported`. LEAP does not hide or alter the live menu.

## Panel target

The default floater has Inventory, Recent, Worn, and Favorites tabs. The visible labels are those names. The panel names are `All Items`, `Recent Items`, `Worn Items`, and `Favorites`. Recent, Worn, and Favorites can be hidden by settings. `inventory.set_tab` shows a hidden tab through the real gear items Show Recent tab, Show Worn tab, or Show Favorites tab, then selects it. A shown tab is `LLTabContainer::getTabVisibility`. The tab panel `getVisible` stays false while another tab is selected.

`inventory.set_filter` filters the active tab. Recent and Worn keep their own tab rules. Worn excludes links. Filter still applies on those tabs. `FSSplitInventorySearchOverTabs` decides whether search text follows a tab change. The reply reports the active tab and the filter the viewer kept.

This plan drives the default tabbed list tree. List view, Gallery view, and Combination view are single-folder choices. This plan does not switch to those views.

If the panel is already in single-folder view, `inventory.get_ui_state` reports that. List commands return `rejected` until the panel is on the default list tree. `inventory.open_panel` calls public `onViewModeClick` only when `isSingleFolderMode` is true, then checks that the default tabbed panel is visible. It does not use the List view gear item for that recovery.

If a destination is outside the active tab results, the caller selects the Inventory tab. LEAP does not change the tab or clear the filter on its own.

A folder opened with Open in new window is a typed inventory instance. LEAP does not drive that instance.

## Load state

`inventory.get_load_state` reports separate facts:

- one folder: `isCategoryComplete`, server descendent count, viewer descendent count, fetch failed or in progress
- one item: record present or still loading
- user inventory: `inventoryFetchStarted`, `inventoryFetchInProgress`, `inventoryFetchCompleted`, loaded item count, loaded folder count, folder fetch active, queued folder fetch count, in-flight fetch count, and unknown-version folder count
- filter and layout: whether the active tree has finished applying the current filter

Original `inventory.get_load_state` returns the viewer `getLoadState` reply. That original reply reports `inventory_fetch_started`, `inventory_fetch_in_progress`, and `inventory_fetch_completed`. Original `inventory_fetch_completed` can be true while user Inventory folders remain unloaded. A caller cannot see loaded counts or whether a folder fetch is active.

`inventory.get_load_state` keeps its current inputs and returns the viewer reply. A call with no `folder_id` and no `item_id` stays a read. The reply includes every `user_inventory` field that `getLoadState` returns. `inventory_fetch_completed` is true only when user Inventory is complete.

`isEverythingFetched` is not the user-Inventory answer. That flag waits for both user inventory and Library recursive fetch.

`fetchDescendentsOf` mainly requests a folder whose version is still unknown. A known-version count mismatch uses the native folder fetch path the viewer already uses for that case.

An empty complete folder, a missing folder, an incomplete folder, and a failed folder are distinct replies. `truncated` means the reply page ended. `incomplete` means load is unfinished.

`inventory.get_direct_descendants` returns a bounded page and a cursor. The caller can walk children without a click. The first page can be `incomplete`.

## Existing viewer paths

LEAP calls these existing paths and uses their rules.

| Need | Existing path |
| --- | --- |
| Open panel | `LLFloaterReg::showInstance("inventory")` |
| User root | `LLInventoryModel::getRootFolderID` |
| Filter | `LLPanelMainInventory::onFilterEdit` on the active tab. The reply and `get_ui_state` report the kept search text from `getFilterSubStringOrig`. `getFilterText` is a type summary. `mFilterText` stays stale until protected `setFilterTextFromFilter`. |
| Tabs | Public `LLTabContainer::selectTabByName` on `inventory filter tabs`. |
| Show a hidden tab | Commit the real gear item that shows Recent, Worn, or Favorites. Those items sit in `tabs_and_views_menu`. |
| Folder load | `LLInventoryModel::isCategoryComplete`, descendent counts, and the native folder fetch. |
| User inventory load | `inventoryFetchStarted`, `inventoryFetchInProgress`, `inventoryFetchCompleted`, loaded item count, loaded folder count, folder fetch active, queued folder fetch count, in-flight fetch count, and unknown-version folder count. |
| Sort | Open the real gear menu, open `sorting_menu` if needed, and commit the matching sort item. `sort_by_name` and `sort_by_recent` sit in that submenu. Read current flags first. Call a flag item only when the value must change, because those two flag items toggle. Reopen the real submenu after a leaf commit. |
| Default list tree | Public `onViewModeClick` only when `isSingleFolderMode` is true. |
| Expand | `LLFolderViewFolder::setOpen` |
| List selection | Public folder view selection methods. If the intended row is not selected, return `not ready`. `LLInventoryPanel::setSelectionByID` can defer. Clear a pending selection request on failure. |
| List actions | Open the real list menu, then commit the live item. That item already calls `LLInventoryPanel::doToSelected`. |
| Open list menu | Select the row. If layout is not ready, return `not ready`. Scroll the row into view. If the row title is not in the viewport, return `not ready`. Then call public `LLFolderView::handleRightMouseDown` at a point in that row title rect. The viewer computes the point. Recheck selection after the handler. |
| Open gear or Add menu | Gear: public `LLMenuButton::handleKeyHere(KEY_RETURN)`. Add: commit `add_btn`, which opens `menu_inventory_add.xml`. |
| Read open menu | Walk the live menu chain from the opened menu. Follow both `LLMenuItemBranchGL` and `LLContextMenuBranch`. Gear submenus Tabs & Views and Sorting are `LLContextMenuBranch`. `getVisibleMenu` returns the first visible menu child and does not name the owner. |
| Commit menu item | Recheck the menu token, then live visibility and enabled state. Then call `LLMenuItemGL::onCommit`. A branch item opens its submenu. If the named item sits in a closed submenu, open that parent branch, then commit the item. Return the live label and the item ID. |
| Delete | Commit the real Delete item. Confirm stays on the shipped callback, which calls `removeSelectedItems`. A folder can keep Delete disabled until the viewer check finishes. Open the menu once. If Delete is disabled, return `rejected` with reason `Delete is disabled` and the menu actions. The caller retries. |
| Move | The caller commits Cut on the source, checks the clipboard, then Paste on the destination. Paste already runs marketplace, outfit, stock, and RLVa checks. A link moves by Cut and Paste of the link UUID. |
| Create folder | Add-menu New Folder selects Inventory and creates at the user root. A folder context menu creates under that folder. Add-menu New Folder is disabled on Recent. The viewer creates the default name and opens the list renamer when that is the user path. |
| Rename | Commit Rename. Bind the live `ren` editor to its UUID. Validate the name. Fill the editor. Call public `finishRenamingItem`. |
| Copy and Cut | Commit the real Copy or Cut item. Check that the clipboard holds the intended UUIDs and mode. A folder can keep Cut disabled until the same viewer check as Delete finishes. Open the menu once. If Cut is disabled, return `rejected` with reason `Cut is disabled` and the menu actions. The caller retries. A move uses Cut and follows that check. |
| Paste | Select the destination folder, open its real menu, commit Paste. |
| Paste As Link | Select the destination folder, open its real menu, commit Paste As Link. The live menu already applies the viewer checks. |
| Create link | The caller commits Copy on the source, checks the clipboard, then Paste As Link on the destination. |
| Protect and Unprotect | List folder menu items `ProtectFolder` and `UnprotectFolder`. Those items write `FSProtectedFolders`. |
| Inspect permissions | Read `LLViewerInventoryItem::getPermissions`. Report owner, anyone, group, and next-owner masks. A link reports the link masks. |
| Inspect folder protect | Read `LLInventoryModel::getProtectedCategories`. Report user-set protect apart from a system folder type. |
| Login | Commit the live enabled `connect_btn` labelled Log In, only in `STATE_LOGIN_WAIT`. `LLButton::onCommit` runs the real button callbacks. |
| Quit | Public `userQuit` |
| Autorespond and Unavailable | Public `gAgent` getters and setters after ready. |
| Startup | Public `LLStartUp::getStartupState` |

`move_items_to_folder` and raw `changeItemParent` skip paste checks. A move uses Cut and Paste.

## Real UI drive

LEAP drives the same controls a user clicks.

1. Select the target by UUID.
2. If that row is not selected and laid out, return `not ready`.
3. Scroll that row into view. `scrollToShowSelection` only sets a flag. If the row title is not in the viewport, return `not ready`.
4. Open the real menu through the existing handler.
5. Recheck selection. If it changed, return `stale`.
6. Bind a menu token to the floater, active tab, ordered selection, and open menu chain.
7. Read the visible menu.
8. Recheck the token, visibility, and enabled state. Commit the named item.
9. Read the UI again: menu closed, editor open, or prompt open.

The caller never sends x or y. The viewer uses a point in the row title rect, in folder-view coordinates. A folder rect includes children. The hit point stays on the title.

`handleRightMouseDown` stays on the fork order: focus, child hit test, menu build, selection adjust, one option pass, show. Restore that order from the current ops branch.

If the row is unloaded, filtered out, or missing, the reply names that reason. If the real UI will not open a menu, or the item is disabled, the reply says so.

## Continuations

A prompt reply is `awaiting_input` unless the caller already supplied that prompt's answer.

Each continuation is one use. LEAP binds it to the live notification UUID, operation stage, panel, tab, relevant UUIDs, and clipboard generation and mode when those apply. Answer on the same viewer turn after the recheck.

`notification.respond` refuses a prompt owned by inventory or quit.

A stale prompt or a timed-out prompt is retired. The reply is `stale`.

Native Delete and marketplace paste confirms still read live state when a person answers in the viewer. LEAP guards only the LEAP answer path.

## Create and rename

`inventory.create_folder` with no destination uses Add-menu New Folder and creates at the user root. With a destination folder, it uses that folder's context menu New Folder.

Named create fills the renamer only when the editor UUID matches the new folder from the native create path. Do not infer that UUID from the default name or the current selection.

The command observes once. If the new folder is not yet visible, the reply is `dispatched` with the destination `folder_id` and `next_step` `rename`. The reply includes `created_id` when that folder is already in inventory. Call `inventory.rename` on `created_id` when the reply includes it. When `created_id` is absent, the caller polls the destination children and `inventory.get_ui_state`. Rename the `rename_editor` `target_id` when that editor is open and that UUID was not present before the create. Otherwise rename only when exactly one new folder UUID is present. If more than one new folder UUID is present, do not rename. Do not infer that UUID from the default name or the current selection. If create succeeds and rename cannot be verified, the reply holds the created UUID, the observed name, and the next step. The caller then calls `inventory.rename` on that UUID.

Rename validates the name against the native editor rules before write. `setText` can truncate. LEAP checks length and allowed characters first.

## Links and permissions

A link is created by Copy of the source, then Paste As Link into the destination.

A link moves by Cut and Paste of the link UUID.

`inventory.resolve_link` reports link kind, target UUID, and unresolved state. A missing local target can mean unloaded.

`inventory.get_permissions` reports the masks the Properties floater shows. If it also reports effective no-mod, no-copy, or no-transfer, it uses the native permission checks and says whether the flags describe the link or the original.

Paste As Link stays disabled when the clipboard type cannot link, the source is Library, or a source folder on the clipboard is a protected folder type. Rely on the live menu.

## Generic menu actions

Copy Name, Copy UUID, Find All Links, and similar list items stay on generic invoke.

Replace Links opens the `linkreplace` floater. The menu commit does not replace links. The reply is `dispatched` and names that floater.

Find Original can open a separate folder window when `FindOriginalOpenWindow` is on. The reply names that window. This plan does not drive that window.

## UI observation

The caller must see what the UI is doing. `inventory.get_ui_state` returns a bounded live snapshot:

- inventory floater visible
- user Inventory root UUID
- visible tabs, active tab, filter on that tab, sort
- folder load, item readiness, and user-inventory fetch state
- current view, so the caller can see if the panel left the default list tree
- list selection
- bounded visible rows, with loading and truncated flags
- open menu token, submenu, item IDs, labels, enabled and checked state
- list rename editor: open or closed, target UUID, current text
- visible notifications: UUID, name, message, buttons, fields
- inventory clipboard: UUIDs, cut or copy mode, generation
- folder protect flag for listed folders

`notification.list` remains the full prompt read. Session tools report login panel state, `StartupState`, Autorespond, and Unavailable. Credentials stay out of every reply.

If a command opens a floater, picker, or second inventory window, the next `get_ui_state` names that window. This change drives the default inventory floater. It reports the other windows so the caller can see them.

## Core viewer changes that remain

Each item is a visibility or entry change. Each item leaves the user path in place.

1. `LLFolderView` rename editor accessors: read `mRenameItem` and `mRenamer` text, and set the editor text before `finishRenamingItem`. Justification: current selection does not prove which row the editor will commit, and the editor fields are protected.
2. Reply-bearing LEAP commands on existing listeners. Justification: shipped `LLNotifications.respond` sends no reply. Session wait and quit need a reply.

Login commits the live Log In button. Privacy of `onClickConnect` does not justify a new public login entry.

Menu open uses existing public handlers. `updateMenuOptions` stays private.

No change to `llinventoryfunctions.cpp` Delete confirm is justified.
No rewrite of `handleRightMouseDown` is justified.
No new paste checker is justified.
Menu list and invoke use the visible menu.

If native create cannot name the new folder UUID, a small create-complete hook needs its own justification. That hook must not write the model.

## Session

- Login uses credentials already set in Firestorm. `session.login` commits the live enabled Log In button only in `STATE_LOGIN_WAIT`.
- Login validation failure and login in progress are separate replies.
- `session.wait_ready` checks `StartupState`, listens for change, and stops at a deadline. The viewer does not block its main loop.
- Quit calls `userQuit`. If `ConfirmQuit` opens, the reply is `awaiting_input`. If quit starts with no prompt, the reply is quit requested. Process exit can close LEAP before a later reply.
- Defaults read live Autorespond and Unavailable after ready, set both on, and return both values.

## Process lifetime

Four processes take part: Supergateway, MCP, Firestorm, and `outleap-agent`.

MCP listens on TCP 9063 before Firestorm starts. Stock `outleap-agent` dials once. It adds process ID and arguments to the handshake, then relays bytes.

Close Firestorm while MCP stays up. The agent child dies. MCP clears that client, retires its continuations, and keeps listen. The next Firestorm run can connect.

Close MCP while Firestorm stays up. TCP ends. Stock `agent.py` stays alive because viewer stdin stays open. The agent does not dial again. Start Firestorm again after MCP listens.

`agent.py`, `protocol.py`, and `bridge.py` stay at `origin/master`.

## Current PR discard list

Restore these shared paths to the fork base:

- `llinventoryfunctions.cpp` and `.h` Delete confirm
- `llfolderview.cpp` right-click order
- Combination selection callbacks
- Direct model writes for move, create, and rename
- Copied `onViewModeClick` logic
- Panel-owned second menu dispatcher
- Hidden or temporary menu builders
- MCP names already removed from C++ stay removed

Also remove MCP code already on `origin/fork`, including `llinventorymcpcontract.h` and `getInventoryMCPState`. Restoring ops changes to that fork base does not remove those files.

Keep additive listener work, Outleap newline MCP, one LEAP session, typed wrappers, late-reply ignore, and stock `agent.py`.

## Concerns

- List Delete confirm still reads the live selection when a person answers the prompt in the viewer. LEAP can recheck selection before it answers that prompt. Guarding a human answer needs a core confirm change. This plan leaves that out.
- Cut and Paste use the viewer clipboard and can change selection. Native paste can reject the batch, prompt first, skip items, or stop after some items moved. The reply uses `completed_partial` only when a write was observed and may be partial.
- Native New Folder creates the default name and may open the list renamer. Named create fills that editor only when the editor UUID matches the new folder.
- Opening a real menu or reading children can start an inventory fetch. The first list can be incomplete.
- An invoked action can open a floater or picker. The next UI state read names that window. This change does not drive that extra window.
- Driving `handleRightMouseDown` needs the target row in view. If the row cannot be brought into view, the reply is `rejected`.
- Gallery view, Combination view, and single-folder view are out of scope. The default list tree, filter, and tabs cover inventory work.
- Library is out of scope.
- Some native paths have no server completion signal. The reply reports local viewer state.
- Saved credentials cover normal login. First-time credential entry is outside `session.login`.
- After MCP stop, stock `outleap-agent` stays up and does not dial again. A new MCP listen needs a new Firestorm start.
- Gear sort flag items toggle. LEAP must read current flags before it commits them.
- Gear submenus are `LLContextMenuBranch`. A walk that follows only `LLMenuItemBranchGL` misses Recent, Worn, Favorites, and the sort items.
- `onFilterEdit` can filter the list while `getFilterText` still returns the old `mFilterText`. The kept search text is `getFilterSubStringOrig`.
- A new folder can show Cut or Delete disabled on the first menu open.
- A shown Recent, Worn, or Favorites tab can keep its panel `getVisible` false until that tab is selected.
- Protect and Unprotect exist on the list folder menu.
- Firestorm Protect applies to folders. Items have no Protect menu. Item modify, copy, and transfer come from `inventory.get_permissions`.
- `inventory.get_permissions` reads local model permissions. If the item is still loading, the reply says so.

## Implementation order

1. Restore Delete confirm and right-click behaviour. Keep LEAP framing and stock agent behaviour. Remove fork MCP contract files.
2. Open the default panel and read the user root, names, and children through LEAP, Outleap, and MCP. Enforce user-Inventory scope.
3. Add UI state, tabs, filter, sort, selection, expand, and load state by calling existing public methods. Drive the default list tree only. Wait for selection and layout.
4. Open the real menus, bind a menu token, read the visible menu, then commit a live enabled item.
5. Add named writes through those real menu items, with guarded continuations. Include copy, cut, paste, paste as link, protect, and unprotect.
6. Add `inventory.get_permissions` and folder protect reads.
7. Expose live UI state: tabs, filter, load state, open menu, rename editor, clipboard, and prompts.
8. Add login by committing the live Log In button, viewer wait for ready, defaults, and quit.

Each viewer adapter stays small enough to review on its own.
