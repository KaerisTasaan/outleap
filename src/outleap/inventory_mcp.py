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

PASTE_PARTIAL_MESSAGE = "Paste complete but may be partial, inspect results to check outcome."
INCOMPLETE_LIST_MESSAGE = "List may be incomplete, inspect load state."
MCP_FRAME_LIMIT = 1024 * 1024
LEAP_HANDSHAKE_SECONDS = 5.0

WRITE_TOOLS = {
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
}

PROMPT_ARGUMENTS = {
    "type": "object",
    "description": (
        "Optional prompt answer. Name one button with button, accept, option, or response."
        " On inventory.continue_action, an answer that selects no button returns rejected"
        " and keeps the continuation."
        " On session.continue_quit, omit arguments or send no button and the viewer answers Quit."
        " A named quit answer that selects no button returns rejected and keeps the continuation."
        " On other inventory tools, an answer that selects no button returns awaiting_input"
        " and leaves the prompt open."
    ),
    "properties": {
        "button": {"type": "string", "description": "Button name from the prompt form."},
        "accept": {
            "type": "boolean",
            "description": (
                "True selects the default button, or the first button."
                " False selects the last button."
                " On ConfirmQuit, true is Quit and false is Do not Quit."
                " On a prompt with no form button, true selects Close."
            ),
        },
        "option": {"type": "integer", "description": "Button index on the prompt form."},
        "response": {"type": "object", "description": "Raw prompt response map."},
    },
}

WRITE_TIMEOUT = (
    " A timeout or a cancel after this call is sent returns unknown outcome. Do not retry that call."
)
READ_TIMEOUT = " A timeout returns LEAP request timed out."
USER_ID = " A Library UUID or a UUID outside user Inventory returns rejected."
OPEN_PROMPT = (
    " While an inventory prompt is open, this call returns rejected with that continuation_id."
    " Answer the prompt with inventory.continue_action first."
)
MENU_WRITE = (
    " The reply result is completed, rejected, stale, dispatched, or awaiting_input."
    " awaiting_input includes continuation_id and the prompt form."
    " Answer that prompt with inventory.continue_action."
    " A disabled menu item returns rejected and the actions list. Read enabled on that list."
    " A rejected reply with reason not ready did not commit the write. The caller may send the command again after the row is ready."
    " A disabled menu item did not commit the write. Read the menu again. Send the command again only when that item is enabled."
    " Do not retry a write whose outcome is unknown."
    + OPEN_PROMPT
    + USER_ID
    + WRITE_TIMEOUT
)
SAME_CALL_PROMPT = (
    " arguments can answer a prompt in the same call."
    " If arguments do not select a button, the reply is awaiting_input and the prompt stays open."
)

TOOLS = {
    "inventory.open_panel": {
        "description": (
            "Open the default inventory floater. Leave single-folder view if that view is on."
            " The reply result is completed, incomplete, or rejected."
            " A panel that is not ready returns rejected with reason not ready."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.get_ui_state": {
        "description": (
            "Return bounded live inventory UI state."
            " max_rows defaults to 100 and must be 1 through 100."
            " cursor resumes a prior page of the same live row view."
            " A cursor suffix that is not a complete non-negative integer returns rejected with reason cursor is invalid."
            " A stale cursor returns stale."
            " The reply can be incomplete. Read get_load_state, then read again."
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_rows": {"type": "integer", "minimum": 1, "maximum": 100},
                "cursor": {"type": "string"},
            },
        },
    },
    "inventory.get_root": {
        "description": "Return the user Inventory root UUID." + READ_TIMEOUT,
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.get_items_info": {
        "description": (
            "Return model info for given user-Inventory UUIDs."
            " A missing item returns incomplete."
            + USER_ID
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["item_ids"],
            "properties": {"item_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.get_direct_descendants": {
        "description": (
            "Return one page of direct children of one user-Inventory folder."
            " limit defaults to 100 and is clamped to 1 through 100."
            " A truncated page returns cursor. Pass that cursor back for the next page."
            " A cursor that is not a complete non-negative integer returns rejected with reason cursor is invalid."
            " The reply can be incomplete while the folder is still loading."
            + USER_ID
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {
                "folder_id": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                "cursor": {"type": "string"},
            },
        },
    },
    "inventory.expand_folder": {
        "description": (
            "Expand one folder. The reply includes expanded."
            + OPEN_PROMPT
            + USER_ID
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}},
        },
    },
    "inventory.collapse_folder": {
        "description": (
            "Collapse one folder. The reply includes expanded."
            + OPEN_PROMPT
            + USER_ID
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}},
        },
    },
    "inventory.set_filter": {
        "description": (
            "Set the filter on the active inventory tab. Return the filter the viewer kept."
            " The reply can be incomplete."
            + OPEN_PROMPT
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["filter"],
            "properties": {"filter": {"type": "string"}},
        },
    },
    "inventory.set_tab": {
        "description": (
            "Select Inventory, Recent, Worn, or Favorites."
            " All Items, Recent Items, and Worn Items name the same tabs."
            " Show a hidden tab first."
            " If the tab show ran and the tab is not yet visible, the reply is dispatched."
            + OPEN_PROMPT
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["tab"],
            "properties": {
                "tab": {
                    "type": "string",
                    "enum": [
                        "Inventory",
                        "All Items",
                        "Recent",
                        "Recent Items",
                        "Worn",
                        "Worn Items",
                        "Favorites",
                    ],
                }
            },
        },
    },
    "inventory.get_load_state": {
        "description": (
            "Report folder completeness, item readiness, and user-inventory fetch progress."
            " An unfinished folder or a loading item returns incomplete."
            + USER_ID
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"folder_id": {"type": "string"}, "item_id": {"type": "string"}},
        },
    },
    "inventory.set_sort": {
        "description": (
            "Set sort flags to the requested values. An omitted flag stays as it is."
            " sort_by date, recent, or most recent sorts by date. Any other sort_by sorts by name."
            " The reply returns the sort the viewer kept."
            + OPEN_PROMPT
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sort_by": {"type": "string"},
                "folders_always_by_name": {"type": "boolean"},
                "system_folders_to_top": {"type": "boolean"},
            },
        },
    },
    "inventory.select": {
        "description": (
            "Replace the selection. Open ancestor folders, then select each row."
            " Return the selection the viewer kept."
            " A row that is not ready returns rejected with reason not ready."
            + OPEN_PROMPT
            + USER_ID
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["object_ids"],
            "properties": {"object_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.add_to_selection": {
        "description": (
            "Add rows to the selection. Open ancestor folders, then select each row."
            " A row that is already selected stays selected. Return the selection the viewer kept."
            " A row that is not ready returns rejected with reason not ready."
            + OPEN_PROMPT
            + USER_ID
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["object_ids"],
            "properties": {"object_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.remove_from_selection": {
        "description": (
            "Remove rows from the selection. Ancestor folders stay as they are."
            " A row the list has not built is left unchanged."
            " Return the selection the viewer kept."
            + OPEN_PROMPT
            + USER_ID
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["object_ids"],
            "properties": {"object_ids": {"type": "array", "items": {"type": "string"}}},
        },
    },
    "inventory.open_menu": {
        "description": (
            "Open the context, gear, or Add menu. menu defaults to context."
            " Any other menu value opens the context menu."
            " A context row that is not ready returns rejected with reason not ready. The menu opens once."
            " The reply includes menu_token and actions. Each action has enabled."
            " Read enabled. Keep menu_token for get_context_actions, invoke_context_action, and close_menu."
            + OPEN_PROMPT
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"menu": {"type": "string", "enum": ["context", "gear", "add"]}},
        },
    },
    "inventory.get_context_actions": {
        "description": (
            "Read the open menu bound to menu_token. Each action has enabled."
            " Read enabled on this reply. Call this again to read the current enabled value."
            " The reply can be incomplete."
            " A token that does not match the live menu returns stale. Open the menu again."
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["menu_token"],
            "properties": {"menu_token": {"type": "string"}},
        },
    },
    "inventory.invoke_context_action": {
        "description": (
            "Commit one item on the bound menu. Read enabled first. Commit only an enabled item."
            " A disabled item returns rejected and leaves the menu open."
            " Show Library returns unsupported."
            + SAME_CALL_PROMPT
            + " A Delete answer that does not proceed returns completed with reason delete cancelled."
            " A Cut answer that does not proceed returns completed with reason cut cancelled."
            " A Rename answer that does not proceed returns completed with reason rename cancelled."
            " A Paste or Paste As Link answer that does not proceed returns completed with reason paste cancelled."
            " Close of a paste prompt with no form button does not proceed."
            " Any other answer that does not proceed returns completed with reason action cancelled."
            + MENU_WRITE
        ),
        "inputSchema": {
            "type": "object",
            "required": ["menu_token", "action_id"],
            "properties": {
                "menu_token": {"type": "string"},
                "action_id": {"type": "string"},
                "arguments": PROMPT_ARGUMENTS,
            },
        },
    },
    "inventory.close_menu": {
        "description": (
            "Close the open menu. A token that does not match the live menu returns stale."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"menu_token": {"type": "string"}},
        },
    },
    "inventory.continue_action": {
        "description": (
            "Answer the prompt bound to continuation_id."
            " arguments must select one prompt button."
            " An answer that selects no button returns rejected and keeps the continuation."
            " A mismatch returns stale and keeps the continuation while the prompt stays open."
            " Answer the same continuation_id again."
            " If the prompt is gone, the reply is stale and the continuation is cleared."
            " A delete answer that does not proceed returns completed with reason delete cancelled."
            " A cut answer that does not proceed returns completed with reason cut cancelled."
            " A rename answer that does not proceed returns completed with reason rename cancelled."
            " A paste answer that does not proceed returns completed with reason paste cancelled."
            " Close of a paste prompt with no form button does not proceed."
            " Any other answer that does not proceed returns completed with reason action cancelled."
            " An accepted delete can return completed, dispatched, or awaiting_input for a follow-on prompt."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["continuation_id"],
            "properties": {
                "continuation_id": {"type": "string"},
                "arguments": PROMPT_ARGUMENTS,
            },
        },
    },
    "inventory.rename": {
        "description": (
            "Rename one inventory object. Supply the new name."
            " The name must be non-empty printable ASCII and must not contain a pipe."
            + SAME_CALL_PROMPT
            + " A rename answer that does not proceed returns completed with reason rename cancelled."
            + MENU_WRITE
        ),
        "inputSchema": {
            "type": "object",
            "required": ["object_id", "name"],
            "properties": {
                "object_id": {"type": "string"},
                "name": {"type": "string"},
                "arguments": PROMPT_ARGUMENTS,
            },
        },
    },
    "inventory.create_folder": {
        "description": (
            "Create a folder. Supply the folder name. Optional folder_id is the destination."
            " Omit folder_id to create in the user Inventory root."
            " The name must be non-empty printable ASCII and must not contain a pipe."
            " The command does not read a prompt answer."
            " If the new folder is not yet visible or not yet renamed, the reply is dispatched"
            " with destination folder_id and next_step rename."
            " The reply includes created_id when that folder is already in inventory."
            " Call inventory.rename on created_id when the reply includes it."
            " When created_id is absent, poll the destination children and inventory.get_ui_state."
            " Rename the rename_editor target_id when that editor is open and that UUID was not present before the create."
            " Otherwise rename only when exactly one new folder UUID is present."
            " If more than one new folder UUID is present, do not rename."
            " Do not infer that UUID from the default name or the current selection."
            + MENU_WRITE
        ),
        "inputSchema": {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string"},
                "folder_id": {"type": "string"},
            },
        },
    },
    "inventory.delete": {
        "description": (
            "Delete the current selection through the Delete menu item."
            " A row that is not ready returns rejected with reason not ready. Commit Delete once when the row is ready."
            " A disabled Delete returns rejected with reason Delete is disabled and the actions list."
            + SAME_CALL_PROMPT
            + " A delete answer that does not proceed returns completed with reason delete cancelled."
            + MENU_WRITE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"arguments": PROMPT_ARGUMENTS},
        },
    },
    "inventory.copy": {
        "description": (
            "Commit Copy on the current selection. The command does not read a prompt answer."
            " A disabled Copy returns rejected and the actions list."
            + MENU_WRITE
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.cut": {
        "description": (
            "Commit Cut on the current selection."
            " A disabled Cut returns rejected with reason Cut is disabled and the actions list."
            + SAME_CALL_PROMPT
            + " A cut answer that does not proceed returns completed with reason cut cancelled."
            + MENU_WRITE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"arguments": PROMPT_ARGUMENTS},
        },
    },
    "inventory.paste": {
        "description": (
            "Commit Paste into the destination folder."
            + SAME_CALL_PROMPT
            + " A paste answer that does not proceed returns completed with reason paste cancelled."
            " Close of a paste prompt with no form button does not proceed."
            " A paste that may be partial returns completed_partial."
            " Inspect the destination after that reply."
            + MENU_WRITE
        ),
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}, "arguments": PROMPT_ARGUMENTS},
        },
    },
    "inventory.paste_link": {
        "description": (
            "Commit Paste As Link into the destination folder."
            + SAME_CALL_PROMPT
            + " A paste answer that does not proceed returns completed with reason paste cancelled."
            " Close of a paste prompt with no form button does not proceed."
            " A paste that may be partial returns completed_partial."
            " Inspect the destination after that reply."
            + MENU_WRITE
        ),
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}, "arguments": PROMPT_ARGUMENTS},
        },
    },
    "inventory.protect": {
        "description": "Commit Protect on a folder." + SAME_CALL_PROMPT + MENU_WRITE,
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}, "arguments": PROMPT_ARGUMENTS},
        },
    },
    "inventory.unprotect": {
        "description": "Commit Unprotect on a folder." + SAME_CALL_PROMPT + MENU_WRITE,
        "inputSchema": {
            "type": "object",
            "required": ["folder_id"],
            "properties": {"folder_id": {"type": "string"}, "arguments": PROMPT_ARGUMENTS},
        },
    },
    "inventory.get_permissions": {
        "description": (
            "Read flags for one user-Inventory object. No UI change."
            " A folder returns protected. An item returns modify, copy, and transfer."
            " A loading item returns incomplete."
            + USER_ID
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["object_id"],
            "properties": {"object_id": {"type": "string"}},
        },
    },
    "inventory.resolve_link": {
        "description": (
            "Resolve one inventory link."
            " An unloaded target returns incomplete."
            " A target outside user Inventory returns unsupported."
            " A broken link returns rejected."
            + USER_ID
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["object_id"],
            "properties": {"object_id": {"type": "string"}},
        },
    },
    "inventory.get_link_replace_state": {
        "description": (
            "Return live Replace Links floater state."
            " A missing or ambiguous floater returns rejected."
            + READ_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.set_link_replace_source": {
        "description": (
            "Assign one user-inventory item as the Replace Links source."
            " The call drives the live drop target."
            " Return current floater state."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["item_id"],
            "properties": {"item_id": {"type": "string"}},
        },
    },
    "inventory.set_link_replace_target": {
        "description": (
            "Assign one user-inventory item as the Replace Links target."
            " The call drives the live drop target."
            " Delete-only mode refuses a target assignment."
            " Return current floater state."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["item_id"],
            "properties": {"item_id": {"type": "string"}},
        },
    },
    "inventory.set_link_replace_delete_only": {
        "description": (
            "Set the Replace Links delete-only check. enabled is required."
            " Return current floater state."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["enabled"],
            "properties": {"enabled": {"type": "boolean"}},
        },
    },
    "inventory.refresh_link_replace": {
        "description": (
            "Refresh the Replace Links count on the live floater."
            " Return current floater state."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.start_link_replace": {
        "description": (
            "Commit Start on the Replace Links floater."
            " A live ConfirmReplaceLink returns awaiting_input."
            " A Start that runs with no prompt returns dispatched with floater state."
            " A missing floater, a busy run, a disabled Start, or an open inventory prompt returns rejected."
            " Answer an owned prompt with inventory.continue_action."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "inventory.stop_link_replace": {
        "description": (
            "Commit Stop on the Replace Links floater."
            " Return current floater state."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.login": {
        "description": (
            "Commit the live Log In button while the viewer waits for login."
            " Then call session.wait_ready."
            " A viewer that is not waiting for login returns rejected."
            " After a mid-session logout, that viewer run cannot return to the login panel."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.login_state": {
        "description": (
            "Read StartupState."
            " After a mid-session logout, StartupState can stay STATE_STARTED."
            " Read notification.list for the logged-out alert."
            + READ_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.wait_ready": {
        "description": (
            "Wait until the viewer reports STATE_STARTED."
            " timeout_seconds defaults to 120 and must be greater than 0 and at most 300."
            " A wait that expires returns rejected."
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout_seconds": {"type": "number", "exclusiveMinimum": 0, "maximum": 300}
            },
        },
    },
    "session.quit": {
        "description": (
            "Run File Quit."
            " ConfirmQuit returns awaiting_input and continuation_id."
            " Answer that prompt with session.continue_quit."
            " If no ConfirmQuit opens, the reply is completed with reason quit requested."
            " After a logout, ConfirmQuit does not open."
            " If the tool returns LEAP is unavailable, MCP cannot quit that viewer."
            " Focus the Firestorm window and press Alt+F4."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.continue_quit": {
        "description": (
            "Answer the bound ConfirmQuit. continuation_id is required."
            " Omit arguments, or send arguments with no button, and the viewer answers Quit."
            " A named answer that selects no button returns rejected and keeps the continuation."
            " A missing or wrong continuation_id returns stale and keeps the continuation."
            " A valid answer returns completed with reason quit requested."
            " Read session.login_state to see whether the viewer is still up."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["continuation_id"],
            "properties": {
                "continuation_id": {"type": "string"},
                "arguments": PROMPT_ARGUMENTS,
            },
        },
    },
    "session.set_autorespond": {
        "description": (
            "Set the Autorespond check. enabled is required."
            " True turns Autorespond on. False turns it off."
            " Return the live autorespond value."
            " A viewer that is not ready returns rejected."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["enabled"],
            "properties": {"enabled": {"type": "boolean"}},
        },
    },
    "session.set_unavailable": {
        "description": (
            "Set the Unavailable check. enabled is required."
            " True turns Unavailable on. False turns it off."
            " Return the live unavailable value."
            " A viewer that is not ready returns rejected."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["enabled"],
            "properties": {"enabled": {"type": "boolean"}},
        },
    },
    "session.set_autorespond_reply": {
        "description": (
            "Set the Autorespond reply text. message is required."
            " Return the live message."
            " While Unavailable is on, an incoming IM uses the Unavailable reply."
            " The Autorespond reply is sent when Autorespond is on and Unavailable is off."
            " A viewer that is not ready returns rejected."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["message"],
            "properties": {"message": {"type": "string"}},
        },
    },
    "session.set_unavailable_reply": {
        "description": (
            "Set the Unavailable reply text. message is required."
            " Return the stored text."
            " A viewer that is not ready returns rejected."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["message"],
            "properties": {"message": {"type": "string"}},
        },
    },
    "session.get_rlv_saved": {
        "description": "Return the saved RestrainedLove setting." + READ_TIMEOUT,
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.get_rlv_live": {
        "description": (
            "Return the live RLV enable flag."
            " Read session.login_state or session.wait_ready to tell whether startup applied the setting."
            + READ_TIMEOUT
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    "session.set_rlv_saved": {
        "description": (
            "Write the saved RestrainedLove setting. enabled is required."
            " Return the saved value."
            " This call does not restart the viewer and does not change live RLV state."
            " A viewer that is not ready returns rejected."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["enabled"],
            "properties": {"enabled": {"type": "boolean"}},
        },
    },
    "notification.list": {
        "description": (
            "List notifications on one channel. channel defaults to Visible."
            " The reply result is completed. An unknown channel returns no notifications list."
            + READ_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"channel": {"type": "string"}},
        },
    },
    "notification.respond": {
        "description": (
            "Answer a standalone notification. Refuse a prompt owned by inventory or quit."
            " Answer an owned inventory prompt with inventory.continue_action."
            " Answer an owned quit prompt with session.continue_quit."
            " A closed notification returns stale."
            + WRITE_TIMEOUT
        ),
        "inputSchema": {
            "type": "object",
            "required": ["uuid", "response"],
            "properties": {"uuid": {"type": "string"}, "response": {"type": "object"}},
        },
    },
}


class UnknownOutcome(Exception):
    """A write was sent and no definitive viewer reply arrived."""


class OwnedPrompt(Exception):
    """notification.respond refused a prompt owned by inventory or quit."""


def _uuid(value: Any) -> uuid.UUID:
    return uuid.UUID(str(value))


def _prompt_key(value: Any) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return str(value)


def _uuid_list(values: Any) -> list:
    return [_uuid(value) for value in values]


def map_viewer_reply(reply: Dict[str, Any]) -> Dict[str, Any]:
    """Keep viewer result values distinct and add inspect messages when the reply has none."""
    mapped = dict(reply)
    result = mapped.get("result")
    if (
        result == "completed_partial"
        and not mapped.get("message")
        and mapped.get("next_step") != "rename"
    ):
        mapped["message"] = PASTE_PARTIAL_MESSAGE
    if result == "incomplete" and not mapped.get("message"):
        mapped["message"] = INCOMPLETE_LIST_MESSAGE
    return mapped


class InventoryMCPServer:
    def __init__(
        self,
        leap_host: str,
        leap_port: int,
        stdin: Optional[asyncio.StreamReader] = None,
        stdout: Optional[TextIO] = None,
        leap_timeout: float = 60.0,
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
        self._accepted: set = set()
        self._owned_prompts: Dict[str, str] = {}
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
            await self._drop_session(self._leap_client)
            await server.wait_closed()

    async def _accept_leap(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._slot_held:
            writer.close()
            await writer.wait_closed()
            return
        client = LEAPClient(LEAPProtocol(reader, writer))
        try:
            await asyncio.wait_for(client.connect(), timeout=LEAP_HANDSHAKE_SECONDS)
        except Exception:
            client.disconnect()
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            return
        if self._slot_held:
            client.disconnect()
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            return
        self._slot_held = True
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
        self._owned_prompts.clear()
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
            reader = asyncio.StreamReader(limit=MCP_FRAME_LIMIT)
            protocol = asyncio.StreamReaderProtocol(reader)
            await asyncio.get_running_loop().connect_read_pipe(lambda: protocol, sys.stdin)
        pending: set = set()
        buffer = bytearray()
        discarding = False
        try:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                if discarding:
                    newline = chunk.find(b"\n")
                    if newline < 0:
                        continue
                    chunk = chunk[newline + 1 :]
                    discarding = False
                    if not chunk:
                        continue
                buffer.extend(chunk)
                while True:
                    newline = buffer.find(b"\n")
                    if newline < 0:
                        if len(buffer) > MCP_FRAME_LIMIT:
                            buffer.clear()
                            discarding = True
                            await self._write_message(
                                {
                                    "jsonrpc": "2.0",
                                    "id": None,
                                    "error": {"code": -32700, "message": "Parse error"},
                                }
                            )
                        break
                    line = bytes(buffer[: newline + 1])
                    del buffer[: newline + 1]
                    if len(line) > MCP_FRAME_LIMIT:
                        await self._write_message(
                            {
                                "jsonrpc": "2.0",
                                "id": None,
                                "error": {"code": -32700, "message": "Parse error"},
                            }
                        )
                        continue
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
                    await self._dispatch_line(request, pending)
        finally:
            for task in list(pending):
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    @staticmethod
    def _valid_request_id(value: Any) -> bool:
        return isinstance(value, (str, int)) and not isinstance(value, bool)

    async def _dispatch_line(self, request: Any, pending: set) -> None:
        request_id = request.get("id") if isinstance(request, dict) else None
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            await self._write_message(
                {
                    "jsonrpc": "2.0",
                    "id": request_id if self._valid_request_id(request_id) else None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                }
            )
            return
        if "id" not in request:
            await self._handle_notification(request)
            return
        if not self._valid_request_id(request_id):
            await self._write_message(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                }
            )
            return
        if not isinstance(request.get("method"), str):
            await self._write_message(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                }
            )
            return
        self._accepted.add(request_id)
        task = asyncio.create_task(self._run_request(request))
        pending.add(task)
        task.add_done_callback(pending.discard)

    async def _handle_notification(self, request: Dict[str, Any]) -> None:
        method = request.get("method")
        if method == "notifications/cancelled":
            params = request.get("params")
            if not isinstance(params, dict):
                return
            request_id = params.get("requestId")
            if not self._valid_request_id(request_id):
                return
            if request_id not in self._accepted and request_id not in self._inflight:
                return
            self._cancelled.add(request_id)
            task = self._inflight.get(request_id)
            if task is not None:
                task.cancel()
            return
        # notifications/initialized and other notices need no reply.

    async def _run_request(self, request: Dict[str, Any]) -> None:
        request_id = request.get("id")
        if request_id in self._cancelled:
            self._cancelled.discard(request_id)
            self._accepted.discard(request_id)
            return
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
            self._accepted.discard(request_id)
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
            if params["name"] not in TOOLS:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {params['name']}"},
                }
            try:
                result = await self._call_tool(request_id, params["name"], params.get("arguments") or {})
                payload = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result, default=str)}],
                        "structuredContent": result,
                    },
                }
                if isinstance(result, dict) and result.get("error"):
                    payload["result"]["isError"] = True
                return payload
            except UnknownOutcome:
                return self._tool_error(request_id, "unknown outcome")
            except OwnedPrompt as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(exc.args[0], default=str)}],
                        "structuredContent": exc.args[0],
                    },
                }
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

    def _remember_owned_prompt(self, name: str, reply: Dict[str, Any]) -> None:
        if reply.get("result") != "awaiting_input":
            if name in {"inventory.continue_action", "session.continue_quit"}:
                reason = reply.get("reason")
                if reply.get("result") in {"rejected", "stale"} and reason in {
                    "selection changed",
                    "tab changed",
                    "panel changed",
                    "folder changed",
                    "clipboard changed",
                    "floater changed",
                    "inputs changed",
                    "answer is empty",
                    "answer does not select a prompt button",
                    "option is out of range",
                    "continuation does not match",
                    "continuation_id is missing",
                }:
                    return
                owner = "inventory" if name.startswith("inventory.") else "quit"
                self._owned_prompts = {
                    key: value
                    for key, value in self._owned_prompts.items()
                    if value != owner
                }
            return
        owner = None
        if name.startswith("inventory."):
            owner = "inventory"
        elif name in {"session.quit", "session.continue_quit"}:
            owner = "quit"
        if owner is None:
            return
        for key in ("continuation_id", "notification_uuid", "uuid"):
            value = reply.get(key)
            if value is not None:
                self._owned_prompts[_prompt_key(value)] = owner

    def _refuse_owned_prompt(self, notification_id: Any) -> None:
        owner = self._owned_prompts.get(_prompt_key(notification_id))
        if owner is None:
            return
        raise OwnedPrompt(
            {
                "result": "rejected",
                "reason": f"prompt owned by {owner}",
            }
        )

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
        if name == "notification.respond":
            self._refuse_owned_prompt(args["uuid"])
        calls: Dict[str, Callable[[], Awaitable[Dict[str, Any]]]] = {
            "inventory.open_panel": lambda: self._inventory.open_panel(),
            "inventory.get_ui_state": lambda: self._inventory.get_ui_state(
                args.get("max_rows", 100), args.get("cursor")
            ),
            "inventory.get_root": lambda: self._inventory.get_root(),
            "inventory.get_items_info": lambda: self._inventory.get_user_items_info(
                _uuid_list(args["item_ids"])
            ),
            "inventory.get_direct_descendants": lambda: self._inventory.get_user_direct_descendants(
                _uuid(args["folder_id"]),
                limit=args.get("limit"),
                cursor=args.get("cursor"),
            ),
            "inventory.expand_folder": lambda: self._inventory.expand_folder(_uuid(args["folder_id"])),
            "inventory.collapse_folder": lambda: self._inventory.collapse_folder(_uuid(args["folder_id"])),
            "inventory.set_filter": lambda: self._inventory.set_filter(args["filter"]),
            "inventory.set_tab": lambda: self._inventory.set_tab(args["tab"]),
            "inventory.get_load_state": lambda: self._inventory.get_load_state(
                folder_id=_uuid(args["folder_id"]) if args.get("folder_id") else None,
                item_id=_uuid(args["item_id"]) if args.get("item_id") else None,
            ),
            "inventory.set_sort": lambda: self._inventory.set_sort(
                sort_by=args.get("sort_by"),
                folders_always_by_name=args.get("folders_always_by_name"),
                system_folders_to_top=args.get("system_folders_to_top"),
            ),
            "inventory.select": lambda: self._inventory.select_objects(_uuid_list(args["object_ids"])),
            "inventory.add_to_selection": lambda: self._inventory.add_to_selection(
                _uuid_list(args["object_ids"])
            ),
            "inventory.remove_from_selection": lambda: self._inventory.remove_from_selection(
                _uuid_list(args["object_ids"])
            ),
            "inventory.open_menu": lambda: self._inventory.open_menu(args.get("menu")),
            "inventory.get_context_actions": lambda: self._inventory.get_context_actions(args["menu_token"]),
            "inventory.invoke_context_action": lambda: self._inventory.invoke_context_action(
                args["menu_token"], args["action_id"], args.get("arguments")
            ),
            "inventory.close_menu": lambda: self._inventory.close_menu(args.get("menu_token")),
            "inventory.continue_action": lambda: self._inventory.continue_action(
                _uuid(args["continuation_id"]), args.get("arguments")
            ),
            "inventory.rename": lambda: self._inventory.rename_object(
                _uuid(args["object_id"]), args["name"], args.get("arguments")
            ),
            "inventory.create_folder": lambda: self._inventory.create_folder(
                args["name"],
                _uuid(args["folder_id"]) if args.get("folder_id") else None,
            ),
            "inventory.delete": lambda: self._inventory.delete_selection(args.get("arguments")),
            "inventory.copy": lambda: self._inventory.copy_selection(),
            "inventory.cut": lambda: self._inventory.cut_selection(args.get("arguments")),
            "inventory.paste": lambda: self._inventory.paste_into(
                _uuid(args["folder_id"]), args.get("arguments")
            ),
            "inventory.paste_link": lambda: self._inventory.paste_link_into(
                _uuid(args["folder_id"]), args.get("arguments")
            ),
            "inventory.protect": lambda: self._inventory.protect_folder(
                _uuid(args["folder_id"]), args.get("arguments")
            ),
            "inventory.unprotect": lambda: self._inventory.unprotect_folder(
                _uuid(args["folder_id"]), args.get("arguments")
            ),
            "inventory.get_permissions": lambda: self._inventory.get_permissions(_uuid(args["object_id"])),
            "inventory.resolve_link": lambda: self._inventory.resolve_link(_uuid(args["object_id"])),
            "inventory.get_link_replace_state": lambda: self._inventory.get_link_replace_state(),
            "inventory.set_link_replace_source": lambda: self._inventory.set_link_replace_source(
                _uuid(args["item_id"])
            ),
            "inventory.set_link_replace_target": lambda: self._inventory.set_link_replace_target(
                _uuid(args["item_id"])
            ),
            "inventory.set_link_replace_delete_only": lambda: self._inventory.set_link_replace_delete_only(
                args.get("enabled")
            ),
            "inventory.refresh_link_replace": lambda: self._inventory.refresh_link_replace(),
            "inventory.start_link_replace": lambda: self._inventory.start_link_replace(),
            "inventory.stop_link_replace": lambda: self._inventory.stop_link_replace(),
            "session.login": lambda: self._login.commit_login(),
            "session.login_state": lambda: self._startup.get_startup_state(),
            "session.wait_ready": lambda: self._wait_ready(args.get("timeout_seconds", 120)),
            "session.quit": lambda: self._app.user_quit(),
            "session.continue_quit": lambda: self._app.continue_quit(
                _uuid(args["continuation_id"]), args.get("arguments")
            ),
            "session.set_autorespond": lambda: self._agent.set_autorespond(args.get("enabled")),
            "session.set_unavailable": lambda: self._agent.set_unavailable(args.get("enabled")),
            "session.set_autorespond_reply": lambda: self._agent.set_autorespond_reply(
                args.get("message")
            ),
            "session.set_unavailable_reply": lambda: self._agent.set_unavailable_reply(
                args.get("message")
            ),
            "session.get_rlv_saved": lambda: self._agent.get_rlv_saved(),
            "session.get_rlv_live": lambda: self._agent.get_rlv_live(),
            "session.set_rlv_saved": lambda: self._agent.set_rlv_saved(args.get("enabled")),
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
                timeout = self._wait_ready_timeout(args.get("timeout_seconds", 120))
            reply = await asyncio.wait_for(result, timeout=timeout)
            mapped = map_viewer_reply(reply)
            self._remember_owned_prompt(name, mapped)
            return mapped
        except asyncio.TimeoutError as exc:
            if name in WRITE_TOOLS:
                raise UnknownOutcome("unknown outcome") from exc
            raise RuntimeError("LEAP request timed out") from exc
        except asyncio.CancelledError:
            raise
        except Exception:
            if (
                name in WRITE_TOOLS
                and self._write_sent.get(request_id)
                and (self._leap_client is None or not self._leap_client.connected)
            ):
                raise UnknownOutcome("unknown outcome")
            raise

    def _wait_ready_timeout(self, timeout_seconds: Any) -> float:
        timeout = self._parse_wait_timeout(timeout_seconds)
        return max(self._leap_timeout, timeout + 5.0)

    def _parse_wait_timeout(self, timeout_seconds: Any) -> float:
        try:
            timeout = float(timeout_seconds)
        except (TypeError, ValueError) as exc:
            raise ValueError("timeout_seconds must be a number") from exc
        if timeout <= 0 or timeout > 300:
            raise ValueError("timeout_seconds must be greater than 0 and at most 300")
        return timeout

    async def _wait_ready(self, timeout_seconds: Any) -> Dict[str, Any]:
        timeout = self._parse_wait_timeout(timeout_seconds)
        return await self._startup.wait_ready(timeout)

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
