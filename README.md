# outleap

# KaerisTasaan fork

This repository is a KaerisTasaan fork of [SaladDais/outleap](https://github.com/SaladDais/outleap).

This fork exists to connect an external inventory MCP process to Firestorm over LEAP.

Related forks:

- [KaerisTasaan/phoenix-firestorm `fork`](https://github.com/KaerisTasaan/phoenix-firestorm/tree/fork)
- [KaerisTasaan/outleap `fork`](https://github.com/KaerisTasaan/outleap/tree/fork)
- [KaerisTasaan/fs-build-variables `fork`](https://github.com/KaerisTasaan/fs-build-variables/tree/fork)
- [KaerisTasaan/autobuild `fork`](https://github.com/KaerisTasaan/autobuild/tree/fork)

Install Outleap from this fork. Firestorm release `Firestorm_Release_7.2.5.81788` launches `--leap` scripts. This fork supplies the LEAP client, `outleap-agent`, and `firestorm-inventory-mcp`.

## Branch design

- `master` is the original Outleap line.
- `fork` holds all KaerisTasaan work.

This `fork` branch adds typed inventory LEAP wrappers and the stdio MCP server `firestorm-inventory-mcp`.

## Inventory MCP

`firestorm-inventory-mcp` uses official Python `mcp` `v2.4.x` (`mcp.server.lowlevel.Server` and `mcp.server.stdio.stdio_server`). Install it with `pip install -e .[mcp]` on Python 3.11 or newer. Core Outleap stays on Python 3.8. An unknown tool name returns JSON-RPC error `-32602`. The process does not speak HTTP. Supergateway owns HTTP and talks stdio to this process. The single-slot TCP `127.0.0.1:9063` LEAP listener starts in the MCP server lifespan.

Start order:

1. Start `firestorm-inventory-mcp`. It listens on TCP `9063`.
2. Start Firestorm with `--leap outleap-agent`. The stock agent dials `127.0.0.1:9063` once.

If Firestorm starts before MCP listens, that viewer run has no LEAP session.

The MCP process accepts one LEAP welcome. A peer that does not send a valid welcome within 5 seconds is dropped, and the slot stays free. A later Firestorm run can still connect.

Lifetime:

- Close Firestorm while MCP stays up. MCP clears the client slot and keeps listen. The next Firestorm run can connect.
- Close MCP while Firestorm stays up. The stock agent does not dial again. Start Firestorm again after MCP listens.
- One Firestorm run and one MCP listen form one LEAP session.
- If the viewer shows the logged-out alert and a tool returns `LEAP is unavailable`, MCP cannot quit that viewer. Focus that Firestorm window and press Alt+F4. Then start Firestorm. Enter on that alert presses View IM & Chat.

Each MCP tool calls one Outleap wrapper and returns the viewer reply. `tools/list` is the description of that reply. `session.login` commits the live Log In button. `session.wait_ready` waits until `StartupState` is `STATE_STARTED`. After `inventory.continue_action` or `session.continue_quit` finishes the bound prompt, MCP drops that prompt ownership. A mismatch that keeps the prompt open keeps the ownership. A late cancel for a finished request does not block a later request with the same id. A cancel whose `requestId` is a boolean is ignored. A read timeout returns `LEAP request timed out`. A write timeout returns `unknown outcome`. A cancel after the write is sent sends no MCP reply. Do not retry that write. Close MCP while Firestorm stays connected, and MCP drops the LEAP session before it exits.

A menu reply includes `actions`. Each action has `enabled`. Read that flag. Invoke an action only when it is enabled. A disabled action returns `rejected` and the same list. The menu opens once. That rejected reply did not commit the write. Read the menu again. Send the command again only when the item is enabled. A `not ready` rejection also did not commit the write. The caller may send that command again after the row is ready. Do not retry a write whose outcome is unknown. `awaiting_input` includes `continuation_id`. Answer an inventory prompt with `inventory.continue_action`. On that call, an answer that selects no button returns `rejected` and keeps that continuation. Answer a quit prompt with `session.continue_quit`. Omit arguments, or send no button, and the viewer answers Quit. A named quit answer that selects no button returns `rejected` and keeps that continuation. On other inventory writes, an answer that selects no button returns `awaiting_input` and leaves the prompt open.

MCP tools:

- `inventory.open_panel`
- `inventory.get_ui_state`
- `inventory.get_root`
- `inventory.get_items_info`
- `inventory.get_direct_descendants`
- `inventory.expand_folder`
- `inventory.collapse_folder`
- `inventory.set_filter`
- `inventory.set_tab`
- `inventory.get_load_state`
- `inventory.set_sort`
- `inventory.select`
- `inventory.add_to_selection`
- `inventory.remove_from_selection`
- `inventory.open_menu`
- `inventory.get_context_actions`
- `inventory.invoke_context_action`
- `inventory.close_menu`
- `inventory.continue_action`
- `inventory.rename`
- `inventory.create_folder`
- `inventory.delete`
- `inventory.copy`
- `inventory.cut`
- `inventory.paste`
- `inventory.paste_link`
- `inventory.protect`
- `inventory.unprotect`
- `inventory.get_permissions`
- `inventory.resolve_link`
- `inventory.get_link_replace_state`
- `inventory.set_link_replace_source`
- `inventory.set_link_replace_target`
- `inventory.set_link_replace_delete_only`
- `inventory.refresh_link_replace`
- `inventory.start_link_replace`
- `inventory.stop_link_replace`
- `session.login`
- `session.login_state`
- `session.wait_ready`
- `session.quit`
- `session.continue_quit`
- `session.set_autorespond`
- `session.set_unavailable`
- `session.set_autorespond_reply`
- `session.set_unavailable_reply`
- `session.get_rlv_saved`
- `session.get_rlv_live`
- `session.set_rlv_saved`
- `notification.list`
- `notification.respond`

The upstream Outleap notes follow.

[![codecov](https://codecov.io/gh/SaladDais/outleap/branch/master/graph/badge.svg?token=FWRKJNNJSZ)](https://codecov.io/gh/SaladDais/outleap)

A Python library using asyncio to control a Second Life viewer over the LEAP protocol.

See <https://bitbucket.org/lindenlab/leap/src/main/> for more details on LEAP.

## Installing

`pip install outleap`, or `pip install -e .` to install from source. Install `firestorm-inventory-mcp` with `pip install -e .[mcp]` on Python 3.11 or newer.

If you want to use the LEAP REPL or UI inspector, do `pip install outleap[tools]`, or `pip install -e .[tools]`.

## Usage

Look in the "[examples](https://github.com/SaladDais/outleap/tree/master/examples)" directory.

You can run a LEAP script with `your_viewer --leap some_script.py` if you have the executable bit set.

```python
import asyncio
import sys

from outleap import LEAPClient, LLViewerControlAPI


async def amain():
    # Create a client speaking LEAP over stdin/stdout and connect it
    async with await LEAPClient.create_stdio_client() as client:
        # Use our typed wrapper around the LLViewerControl LEAP API
        viewer_control_api = LLViewerControlAPI(client)
        # Ask for a config value and print it in the viewer logs
        print(await viewer_control_api.get("Global", "StatsPilotFile"), file=sys.stderr)


asyncio.run(amain())
```

If you just want to play around with the LEAP APIs:

```bash
$ outleap-repl
# ... in another terminal ...
$ viewer --leap outleap-agent
```

will give you an interactive REPL with a LEAP `client` object, with all the
API wrappers already imported:

```ipython
>>> floater_api = LLFloaterRegAPI(client)
>>> floater_api.show_instance(name="preferences")
>>> window_api = LLWindowAPI(client)
>>> prefs_path = UIPath.for_floater("Preferences")
>>> pprint.pp(await window_api.get_info(prefs_path))
{'available': True,
 'class': '19LLFloaterPreference',
 'enabled': 1,
 'enabled_chain': 1,
 'path': '/main_view/menu_stack/world_panel/Floater View/Preferences',
 'rect': {'bottom': 234, 'left': 593, 'right': 1255, 'top': 762},
 'value': None,
 'visible': 1,
 'visible_chain': 1}
```

Similarly, there's an interactive UI tree inspector available through `outleap-inspector`.
It can be launched through `viewer --leap outleap-inspector`.

![Screenshot of outleap-inspector](https://github.com/SaladDais/outleap/blob/master/static/inspector_screenshot.png?raw=true)

## What viewers does LEAP even work in?

Due to the fact that LEAP has only historically been used internally for testing, or for
integration with the official viewer's updater, many viewers have disabled LEAP
both intentionally or accidentally.

The code in the upstream viewer also appears to refuse to launch LEAP scripts if the updater
isn't present, which I don't entirely understand. I can't compile it to check.

### Does it work in Firestorm?

Yes, for Firestorm release `Firestorm_Release_7.2.5.81788`. Current Firestorm source processes `--leap` and calls `LLLeap::create`. Install Outleap from this fork, then launch the viewer with `--leap outleap-agent` or another LEAP script from this fork.

### Does it work in Alchemy?

[Probably not, and definitely not on Linux](https://git.alchemyviewer.org/alchemy/alchemy-next/-/blob/4f3b0d10e2f9db30e9e16bedbc4602b6d7bb5dda/indra/newview/llappviewer.cpp#L1183-1281).
Alchemy does the same SL updater presence checks as upstream before attempting to launch LEAP scripts, which
I imagine wouldn't succeed. Haven't tried.

### Does it work in LL's official viewer?

Yeah, probably.

### Does it work in `<other viewer>`?

No, probably not.

## Credits

The project scaffolding is based on code from https://github.com/MatthieuDartiailh/bytecode
