import asyncio
import uuid

import outleap

from . import BaseClientTest


class TestWrappers(BaseClientTest):
    async def _fake_acks(self, start: int, end: int):
        for i in range(start, end):
            await asyncio.sleep(0.05)
            self.protocol.inbound_messages.put_nowait(
                {
                    "pump": "reply_pump",
                    "data": {
                        "handled": True,
                        "reqid": i,
                    },
                }
            )

    async def test_mouse_click(self):
        self._write_welcome()
        await self.client.connect()
        llwindow_api = outleap.LLWindowAPI(self.client)

        # Make sure the request looks like what we'd expect
        fut = llwindow_api.mouse_click(x=0, y=1, mask=["CTL"], button="LEFT")
        await asyncio.gather(fut, self._fake_acks(1, 3))
        self.assertDictEqual(
            {
                "pump": "LLWindow",
                "data": {
                    "x": 0,
                    "y": 1,
                    "mask": ["CTL"],
                    "button": "LEFT",
                    "op": "mouseUp",
                    "reply": "reply_pump",
                    "reqid": 2,
                },
            },
            self.protocol.sent_messages[-1],
        )
        self.assertEqual(2, len(self.protocol.sent_messages[-1]))

    async def test_key_press(self):
        self._write_welcome()
        await self.client.connect()
        llwindow_api = outleap.LLWindowAPI(self.client)

        # Make sure the request looks like what we'd expect
        fut = llwindow_api.key_press(char="f", mask=["CTL"])
        await asyncio.gather(fut, self._fake_acks(1, 3))

        self.assertDictEqual(
            {
                "pump": "LLWindow",
                "data": {"char": "f", "mask": ["CTL"], "op": "keyUp", "reply": "reply_pump", "reqid": 2},
            },
            self.protocol.sent_messages[-1],
        )
        self.assertEqual(2, len(self.protocol.sent_messages[-1]))

    async def test_uipath_key_down(self):
        self._write_welcome()
        await self.client.connect()

        llwindow_api = outleap.LLWindowAPI(self.client)
        fut = llwindow_api.key_down(char="f", path=outleap.UIPath.for_floater("foo") / "bar_elem")
        await asyncio.gather(fut, self._fake_acks(1, 2))

        self.assertDictEqual(
            {
                "pump": "LLWindow",
                "data": {
                    "char": "f",
                    "path": "/main_view/menu_stack/world_panel/Floater View/foo/bar_elem",
                    "op": "keyDown",
                    "reply": "reply_pump",
                    "reqid": 1,
                },
            },
            self.protocol.sent_messages[-1],
        )

    async def test_stats_get_perf_data(self):
        self._write_welcome()
        await self.client.connect()

        stats_api = outleap.LLStatsAPI(self.client)
        fut = stats_api.get_perf_data()
        self.assertDictEqual(
            {
                "pump": "LLStats",
                "data": {
                    "op": "getPerfData",
                    "reply": "reply_pump",
                    "reqid": 1,
                },
            },
            self.protocol.sent_messages[-1],
        )
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {
                    "stats": {"memory": {"texture_bytes_alloc_mb": 42}},
                    "reqid": 1,
                },
            }
        )
        self.assertEqual({"memory": {"texture_bytes_alloc_mb": 42}}, await fut)

    async def test_media_wrapper(self):
        self._write_welcome()
        await self.client.connect()

        media_api = outleap.LLMediaAPI(self.client)
        fut = media_api.get_media_info("/foo/bar.png")
        self.assertDictEqual(
            {
                "pump": "LLMediaAPI",
                "data": {
                    "op": "getMediaInfo",
                    "path": "/foo/bar.png",
                    "reply": "reply_pump",
                    "reqid": 1,
                },
            },
            self.protocol.sent_messages[-1],
        )
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {"width": 64, "reqid": 1},
            }
        )
        self.assertEqual({"width": 64}, await fut)

        fut = media_api.get_media_text("/foo/bar.txt")
        self.assertDictEqual(
            {
                "pump": "LLMediaAPI",
                "data": {
                    "op": "getMediaText",
                    "path": "/foo/bar.txt",
                    "reply": "reply_pump",
                    "reqid": 2,
                },
            },
            self.protocol.sent_messages[-1],
        )
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {"text": "hello", "reqid": 2},
            }
        )
        self.assertEqual({"text": "hello"}, await fut)

    async def test_command_wrapper(self):
        self._write_welcome()
        await self.client.connect()

        llwindow_api = outleap.CommandAPI(self.client)
        fut = llwindow_api.get_api("foo")
        self.assertDictEqual(
            {
                "pump": self.client.cmd_pump,
                "data": {
                    "api": "foo",
                    "op": "getAPI",
                    "reply": "reply_pump",
                    "reqid": 1,
                },
            },
            self.protocol.sent_messages[-1],
        )
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {
                    "whatever": "foo",
                    "reqid": 1,
                },
            }
        )
        self.assertEqual("foo", (await fut)["whatever"])

    async def test_get_subtree(self):
        self._write_welcome()
        await self.client.connect()

        llwindow_api = outleap.LLWindowAPI(self.client)
        fut = asyncio.create_task(llwindow_api.get_subtree(outleap.UIPath("/main_view/foo")))
        await asyncio.sleep(0)
        self.assertDictEqual(
            {
                "pump": "LLWindow",
                "data": {
                    "op": "getSubtree",
                    "under": "/main_view/foo",
                    "reply": "reply_pump",
                    "reqid": 1,
                },
            },
            self.protocol.sent_messages[-1],
        )
        tree = {
            "path": "/main_view/foo",
            "visible": True,
            "children": [
                {"path": "/main_view/foo/bar", "visible": False, "children": []},
            ],
        }
        self.protocol.inbound_messages.put_nowait({"pump": "reply_pump", "data": {**tree, "reqid": 1}})
        self.assertEqual(tree, await fut)

    async def test_get_subtree_root(self):
        self._write_welcome()
        await self.client.connect()

        llwindow_api = outleap.LLWindowAPI(self.client)
        fut = asyncio.create_task(llwindow_api.get_subtree())
        await asyncio.sleep(0)
        self.assertEqual("", self.protocol.sent_messages[-1]["data"]["under"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"path": "/", "children": [], "reqid": 1}}
        )
        self.assertEqual({"path": "/", "children": []}, await fut)

    async def test_get_subtree_error(self):
        self._write_welcome()
        await self.client.connect()

        llwindow_api = outleap.LLWindowAPI(self.client)
        fut = asyncio.create_task(llwindow_api.get_subtree("/bogus"))
        await asyncio.sleep(0)
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {
                    "error": "getSubtree request specified invalid \"under\" path: '/bogus'",
                    "reqid": 1,
                },
            }
        )
        with self.assertRaises(ValueError):
            await fut

    async def test_inventory_ui_state_wrapper(self):
        self._write_welcome()
        await self.client.connect()

        inventory_api = outleap.LLInventoryAPI(self.client)
        folder_id = uuid.uuid4()
        fut = inventory_api.get_ui_state(25, cursor="view:25")
        self.assertDictEqual(
            {
                "pump": "LLInventory",
                "data": {
                    "max_rows": 25,
                    "cursor": "view:25",
                    "op": "getUIState",
                    "reply": "reply_pump",
                    "reqid": 1,
                },
            },
            self.protocol.sent_messages[-1],
        )
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"ui_state_version": 4, "reqid": 1}}
        )
        self.assertEqual({"ui_state_version": 4}, await fut)

        fut = inventory_api.expand_folder(folder_id)
        self.assertEqual(folder_id, self.protocol.sent_messages[-1]["data"]["folder_id"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"expanded": True, "reqid": 2}}
        )
        self.assertEqual({"expanded": True}, await fut)

        with self.assertRaises(ValueError):
            inventory_api.get_ui_state(0)

    async def test_inventory_context_and_link_wrappers(self):
        self._write_welcome()
        await self.client.connect()

        inventory_api = outleap.LLInventoryAPI(self.client)
        object_id = uuid.uuid4()

        fut = inventory_api.get_context_actions("menu-1")
        self.assertEqual("getContextActions", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual("menu-1", self.protocol.sent_messages[-1]["data"]["menu_token"])
        self.protocol.inbound_messages.put_nowait({"pump": "reply_pump", "data": {"actions": [], "reqid": 1}})
        self.assertEqual({"actions": []}, await fut)

        fut = inventory_api.resolve_link(object_id)
        self.assertEqual("resolveLink", self.protocol.sent_messages[-1]["data"]["op"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"status": "resolved", "reqid": 2}}
        )
        self.assertEqual({"status": "resolved"}, await fut)

    async def test_inventory_write_wrapper_signatures(self):
        self._write_welcome()
        await self.client.connect()

        inventory_api = outleap.LLInventoryAPI(self.client)
        object_id = uuid.uuid4()
        folder_id = uuid.uuid4()
        continuation_id = uuid.uuid4()

        cases = [
            (lambda: inventory_api.select_objects([object_id]), "selectObjects", {"object_ids": [object_id]}),
            (
                lambda: inventory_api.add_to_selection([object_id]),
                "addToSelection",
                {"object_ids": [object_id]},
            ),
            (
                lambda: inventory_api.remove_from_selection([object_id]),
                "removeFromSelection",
                {"object_ids": [object_id]},
            ),
            (
                lambda: inventory_api.set_sort(sort_by="name", folders_always_by_name=True),
                "setSort",
                {"sort_by": "name", "folders_always_by_name": True},
            ),
            (
                lambda: inventory_api.invoke_context_action("menu-1", "delete"),
                "invokeContextAction",
                {"menu_token": "menu-1", "action_id": "delete"},
            ),
            (
                lambda: inventory_api.continue_action(continuation_id, {"ok": True}),
                "continueAction",
                {"continuation_id": continuation_id, "arguments": {"ok": True}},
            ),
            (
                lambda: inventory_api.rename_object(object_id, "Coat"),
                "renameObject",
                {"object_id": object_id, "name": "Coat"},
            ),
            (lambda: inventory_api.create_folder("Clothes"), "createFolder", {"name": "Clothes"}),
            (lambda: inventory_api.delete_selection(), "deleteSelection", {}),
            (lambda: inventory_api.open_panel(), "openPanel", {}),
            (lambda: inventory_api.get_root(), "getRoot", {}),
            (lambda: inventory_api.set_tab("Inventory"), "setTab", {"tab": "Inventory"}),
            (
                lambda: inventory_api.get_load_state(folder_id=folder_id),
                "getLoadState",
                {"folder_id": folder_id},
            ),
            (lambda: inventory_api.open_menu("gear"), "openMenu", {"menu": "gear"}),
            (lambda: inventory_api.close_menu("menu-1"), "closeMenu", {"menu_token": "menu-1"}),
            (lambda: inventory_api.copy_selection(), "copySelection", {}),
            (lambda: inventory_api.cut_selection(), "cutSelection", {}),
            (lambda: inventory_api.paste_into(folder_id), "pasteInto", {"folder_id": folder_id}),
            (lambda: inventory_api.paste_link_into(folder_id), "pasteLinkInto", {"folder_id": folder_id}),
            (lambda: inventory_api.protect_folder(folder_id), "protectFolder", {"folder_id": folder_id}),
            (lambda: inventory_api.unprotect_folder(folder_id), "unprotectFolder", {"folder_id": folder_id}),
            (lambda: inventory_api.get_permissions(object_id), "getPermissions", {"object_id": object_id}),
            (
                lambda: inventory_api.get_user_items_info([object_id]),
                "getUserItemsInfo",
                {"item_ids": [object_id]},
            ),
            (
                lambda: inventory_api.get_user_direct_descendants(folder_id, limit=10, cursor="c1"),
                "getUserDirectDescendants",
                {"folder_id": folder_id, "limit": 10, "cursor": "c1"},
            ),
            (lambda: inventory_api.get_link_replace_state(), "getLinkReplaceState", {}),
            (
                lambda: inventory_api.set_link_replace_source(object_id),
                "setLinkReplaceSource",
                {"item_id": object_id},
            ),
            (
                lambda: inventory_api.set_link_replace_target(object_id),
                "setLinkReplaceTarget",
                {"item_id": object_id},
            ),
            (
                lambda: inventory_api.set_link_replace_delete_only(True),
                "setLinkReplaceDeleteOnly",
                {"enabled": True},
            ),
            (lambda: inventory_api.refresh_link_replace(), "refreshLinkReplace", {}),
            (lambda: inventory_api.start_link_replace(), "startLinkReplace", {}),
            (lambda: inventory_api.stop_link_replace(), "stopLinkReplace", {}),
            (lambda: inventory_api.get_items_info([object_id]), "getItemsInfo", {"item_ids": [object_id]}),
            (
                lambda: inventory_api.get_direct_descendants(folder_id),
                "getDirectDescendants",
                {"folder_id": folder_id},
            ),
        ]
        for index, (call, op, payload) in enumerate(cases, start=1):
            fut = call()
            sent = self.protocol.sent_messages[-1]
            self.assertEqual("LLInventory", sent["pump"])
            self.assertEqual(op, sent["data"]["op"])
            for key, value in payload.items():
                self.assertEqual(value, sent["data"][key])
            self.assertEqual("reply_pump", sent["data"]["reply"])
            self.protocol.inbound_messages.put_nowait(
                {"pump": "reply_pump", "data": {"result": "completed", "reqid": index}}
            )
            self.assertEqual({"result": "completed"}, await fut)

        self.assertFalse(hasattr(inventory_api, "select_object"))
        self.assertFalse(hasattr(inventory_api, "delete_object"))
        self.assertFalse(hasattr(inventory_api, "move_object"))
        self.assertFalse(hasattr(inventory_api, "move_objects"))
        self.assertFalse(hasattr(inventory_api, "create_link"))
        self.assertFalse(hasattr(inventory_api, "enter_single_folder"))
        self.assertFalse(hasattr(inventory_api, "leave_single_folder"))
        self.assertFalse(hasattr(inventory_api, "set_view_mode"))

    async def test_session_and_notification_wrapper_signatures(self):
        self._write_welcome()
        await self.client.connect()

        login_api = outleap.LLPanelLoginAPI(self.client)
        fut = login_api.commit_login()
        self.assertEqual("LLPanelLogin", self.protocol.sent_messages[-1]["pump"])
        self.assertEqual("commitLogin", self.protocol.sent_messages[-1]["data"]["op"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"result": "started", "reqid": 1}}
        )
        self.assertEqual({"result": "started"}, await fut)
        self.assertFalse(hasattr(login_api, "click_connect"))

        startup_api = outleap.LLStartUpAPI(self.client)
        startup_api.post_startup_state()
        self.assertEqual("LLStartUp", self.protocol.sent_messages[-1]["pump"])
        self.assertEqual("postStartupState", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertNotIn("reply", self.protocol.sent_messages[-1]["data"])
        self.assertNotIn("reqid", self.protocol.sent_messages[-1]["data"])

        fut = startup_api.get_startup_state()
        self.assertEqual("LLStartUp", self.protocol.sent_messages[-1]["pump"])
        self.assertEqual("getStartupState", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual("reply_pump", self.protocol.sent_messages[-1]["data"]["reply"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"str": "STATE_STARTED", "reqid": 2}}
        )
        self.assertEqual({"str": "STATE_STARTED"}, await fut)

        fut = startup_api.wait_ready(12)
        self.assertEqual("waitReady", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual(12, self.protocol.sent_messages[-1]["data"]["timeout_seconds"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"result": "completed", "state": "STATE_STARTED", "reqid": 3}}
        )
        self.assertEqual({"result": "completed", "state": "STATE_STARTED"}, await fut)

        app_api = outleap.LLAppViewerAPI(self.client)
        fut = app_api.user_quit()
        self.assertEqual("userQuit", self.protocol.sent_messages[-1]["data"]["op"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"result": "awaiting_input", "reqid": 4}}
        )
        self.assertEqual({"result": "awaiting_input"}, await fut)

        continuation = uuid.uuid4()
        fut = app_api.continue_quit(continuation, {"ok": True})
        self.assertEqual("continueQuit", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual(continuation, self.protocol.sent_messages[-1]["data"]["continuation_id"])
        self.assertEqual({"ok": True}, self.protocol.sent_messages[-1]["data"]["arguments"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"result": "completed", "reqid": 5}}
        )
        self.assertEqual({"result": "completed"}, await fut)

        agent_api = outleap.LLAgentAPI(self.client)
        fut = agent_api.set_autorespond(True)
        self.assertEqual("setAutorespond", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual(True, self.protocol.sent_messages[-1]["data"]["enabled"])
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {"autorespond": True, "reqid": 6},
            }
        )
        self.assertEqual({"autorespond": True}, await fut)

        fut = agent_api.set_unavailable(True)
        self.assertEqual("setUnavailable", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual(True, self.protocol.sent_messages[-1]["data"]["enabled"])
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {"unavailable": True, "reqid": 7},
            }
        )
        self.assertEqual({"unavailable": True}, await fut)

        fut = agent_api.set_autorespond_reply("offline")
        self.assertEqual("setAutorespondReply", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual("offline", self.protocol.sent_messages[-1]["data"]["message"])
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {"message": "offline", "reqid": 8},
            }
        )
        self.assertEqual({"message": "offline"}, await fut)

        fut = agent_api.set_unavailable_reply("busy")
        self.assertEqual("setUnavailableReply", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual("busy", self.protocol.sent_messages[-1]["data"]["message"])
        self.protocol.inbound_messages.put_nowait(
            {
                "pump": "reply_pump",
                "data": {"message": "busy", "reqid": 9},
            }
        )
        self.assertEqual({"message": "busy"}, await fut)

        fut = agent_api.get_rlv_saved()
        self.assertEqual("getRlvSaved", self.protocol.sent_messages[-1]["data"]["op"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"rlv_saved": False, "reqid": 10}}
        )
        self.assertEqual({"rlv_saved": False}, await fut)

        fut = agent_api.get_rlv_live()
        self.assertEqual("getRlvLive", self.protocol.sent_messages[-1]["data"]["op"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"rlv_live": False, "reqid": 11}}
        )
        self.assertEqual({"rlv_live": False}, await fut)

        fut = agent_api.set_rlv_saved(True)
        self.assertEqual("setRlvSaved", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual(True, self.protocol.sent_messages[-1]["data"]["enabled"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"rlv_saved": True, "reqid": 12}}
        )
        self.assertEqual({"rlv_saved": True}, await fut)

        notes_api = outleap.LLNotificationsAPI(self.client)
        fut = notes_api.list_channel_notifications()
        self.assertEqual("listChannelNotifications", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual("Visible", self.protocol.sent_messages[-1]["data"]["channel"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"notifications": [], "reqid": 13}}
        )
        self.assertEqual({"notifications": []}, await fut)

        note_id = uuid.uuid4()
        fut = notes_api.respond_with_reply(note_id, {"ok": True})
        self.assertEqual("respondWithReply", self.protocol.sent_messages[-1]["data"]["op"])
        self.assertEqual(note_id, self.protocol.sent_messages[-1]["data"]["uuid"])
        self.protocol.inbound_messages.put_nowait(
            {"pump": "reply_pump", "data": {"result": "completed", "reqid": 14}}
        )
        self.assertEqual({"result": "completed"}, await fut)
