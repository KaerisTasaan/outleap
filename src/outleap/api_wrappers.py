from __future__ import annotations

import abc
import asyncio
import pathlib
import uuid
from typing import *

from .client import COMMAND_PUMP, PUMP_NAME_TYPE, CommandPumpToken, LEAPClient
from .ui_elems import UI_PATH_TYPE, UIPath


class LEAPAPIWrapper(abc.ABC):
    """Base class for classes wrapping specific LEAP APIs"""

    PUMP_NAME: Optional[PUMP_NAME_TYPE] = None

    def __init__(self, client: LEAPClient, pump_name: Optional[PUMP_NAME_TYPE] = None):
        super().__init__()
        self._client = client
        self._pump_name = pump_name or self.PUMP_NAME
        assert self._pump_name


class LEAPAPIError(Exception):
    """Error reported from API."""

    response_data: Dict

    def __init__(self, error_message: str, response_data: Dict):
        super().__init__(error_message)
        self.response_data = response_data


async def _response_handler(data_fut: Awaitable[Dict]) -> Dict:
    """Checks if there's an error and throws it if so."""
    response = await data_fut
    if err_msg := response.get("error"):
        raise LEAPAPIError(err_msg, response)
    return response


async def _viewer_reply(data_fut: Awaitable[Dict]) -> Dict:
    """Return the viewer reply, including rejected and other result values."""
    return await data_fut


async def _data_unwrapper(data_fut: Awaitable[Dict], inner_elem: str) -> Any:
    """Unwraps part of the data future while allowing the request itself to remain synchronous"""
    # We want the request to be sent immediately, without requiring the request to be `await`ed first,
    # but that means that we have to return a `Coroutine` that will pull the value out of the dict
    # rather than directly returning the `Future`.
    response = await _response_handler(data_fut)
    return response[inner_elem]


class CommandAPI(LEAPAPIWrapper):
    PUMP_NAME = COMMAND_PUMP

    def get_apis(self) -> Awaitable[dict]:
        """
        Get a list of all available LLEventAPI instances

        Returns a dict of API name -> API details
        """
        return self._client.command(self._pump_name, "getAPIs")

    def get_api(self, api_name: str) -> Awaitable[dict]:
        """Get details about a specific LLEventAPI instance, including supported methos"""
        return self._client.command(self._pump_name, "getAPI", {"api": api_name})

    def ping(self) -> Awaitable[None]:
        """Send a ping and await the pong"""
        return self._client.command(self._pump_name, "ping")

    def start_listening(self, listener_name: str, source_pump: PUMP_NAME_TYPE) -> Awaitable[bool]:
        """Start listening on a specific pump, using `listener_name`"""
        if isinstance(source_pump, CommandPumpToken):
            source_pump = self._client.cmd_pump
        fut = self._client.command(
            self._pump_name,
            "listen",
            {
                "listener": listener_name,
                "source": source_pump,
            },
        )
        return _data_unwrapper(fut, "status")

    def stop_listening(self, listener_name: str, source_pump: PUMP_NAME_TYPE) -> Awaitable[bool]:
        """Stop `listener_name` from listening on a specific pump"""
        if isinstance(source_pump, CommandPumpToken):
            source_pump = self._client.cmd_pump
        fut = self._client.command(
            self._pump_name,
            "stoplistening",
            {
                "listener": listener_name,
                "source": source_pump,
            },
        )
        return _data_unwrapper(fut, "status")


class LLWindowAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLWindow"

    MASK_TYPE = Optional[Collection[str]]
    KEYCODE_TYPE = Optional[int]
    KEYSYM_TYPE = Optional[str]
    CHAR_TYPE = Optional[str]
    MOUSE_COORD_TYPE: Optional[int]

    def _convert_key_payload(
        self,
        /,
        *,
        keycode: KEYCODE_TYPE,
        keysym: KEYSYM_TYPE,
        char: CHAR_TYPE,
        mask: MASK_TYPE,
        path: UI_PATH_TYPE,
    ) -> Dict:
        if keycode is not None:
            payload: Dict = {"keycode": keycode}
        elif keysym is not None:
            payload: Dict = {"keysym": keysym}
        elif char is not None:
            payload: Dict = {"char": char}
        else:
            raise ValueError("Didn't have one of keycode, keysym or char")

        if path:
            payload["path"] = str(path)
        if mask:
            payload["mask"] = mask

        return payload

    def key_down(
        self,
        /,
        *,
        mask: MASK_TYPE = None,
        keycode: KEYCODE_TYPE = None,
        keysym: KEYSYM_TYPE = None,
        char: CHAR_TYPE = None,
        path: UI_PATH_TYPE = None,
    ) -> Optional[asyncio.Future]:
        """Simulate a key being pressed down"""
        payload = self._convert_key_payload(keysym=keysym, keycode=keycode, char=char, mask=mask, path=path)
        return self._client.command(self._pump_name, "keyDown", payload)

    def key_up(
        self,
        /,
        *,
        mask: MASK_TYPE = None,
        keycode: KEYCODE_TYPE = None,
        keysym: KEYSYM_TYPE = None,
        char: CHAR_TYPE = None,
        path: UI_PATH_TYPE = None,
    ) -> Optional[asyncio.Future]:
        """Simulate a key being released"""
        payload = self._convert_key_payload(keysym=keysym, keycode=keycode, char=char, mask=mask, path=path)
        return self._client.command(self._pump_name, "keyUp", payload)

    async def key_press(
        self,
        /,
        *,
        mask: MASK_TYPE = None,
        keycode: KEYCODE_TYPE = None,
        keysym: KEYSYM_TYPE = None,
        char: CHAR_TYPE = None,
        path: UI_PATH_TYPE = None,
    ) -> None:
        """Simulate a key being pressed down and immediately released"""
        await self.key_down(mask=mask, keycode=keycode, keysym=keysym, char=char, path=path)
        await self.key_up(mask=mask, keycode=keycode, keysym=keysym, char=char, path=path)

    async def text_input(self, text_input: str, path: UI_PATH_TYPE = None) -> None:
        """Simulate a user typing a string of text"""
        # TODO: Uhhhhh I can't see how the key* APIs could possibly handle i18n correctly,
        #  what with all the U8s. Maybe I'm just dumb?
        for char in text_input:
            await self.key_press(char=char, path=path)

    def paste_text(self, text: str, path: Optional[UI_PATH_TYPE] = None) -> Awaitable[Dict]:
        payload = {"text": text}
        if path:
            payload["path"] = str(path)
        fut = self._client.command(
            self._pump_name,
            "pasteText",
            data=payload,
        )
        return _response_handler(fut)

    async def get_paths(self, under: Optional[UI_PATH_TYPE] = None) -> List[UIPath]:
        """Get all UI paths under the root, or under a path if specified"""
        resp = await self._client.command(self._pump_name, "getPaths", {"under": str(under or "")})
        if error := resp.get("error"):
            raise ValueError(error)
        return [UIPath(path) for path in resp.get("paths", [])]

    async def get_info(self, path: UI_PATH_TYPE) -> Dict:
        """Get info about an element specified by path"""
        return await self._client.command(self._pump_name, "getInfo", {"path": str(path)})

    async def get_subtree(self, under: Optional[UI_PATH_TYPE] = None) -> Dict:
        """
        Get a nested tree of info for an element and all its descendants

        Starts from the root if `under` isn't specified. Each node contains
        the same fields as `get_info()`, plus a "children" list of child nodes.
        """
        resp = await self._client.command(self._pump_name, "getSubtree", {"under": str(under or "")})
        if error := resp.get("error"):
            raise ValueError(error)
        return resp

    def _build_mouse_payload(
        self,
        /,
        *,
        x: MOUSE_COORD_TYPE,
        y: MOUSE_COORD_TYPE,
        path: UI_PATH_TYPE,
        mask: MASK_TYPE,
        button: str = None,
    ) -> Dict:
        if path is not None:
            payload: Dict = {"path": str(path)}
        elif x is not None and y is not None:
            payload: Dict = {"x": x, "y": y}
        else:
            raise ValueError("Didn't have one of x + y or path")

        if mask:
            payload["mask"] = mask
        if button:
            payload["button"] = button

        return payload

    def mouse_down(
        self,
        /,
        *,
        x: MOUSE_COORD_TYPE = None,
        y: MOUSE_COORD_TYPE = None,
        path: UI_PATH_TYPE = None,
        mask: MASK_TYPE = None,
        button: str,
    ) -> Awaitable[Dict]:
        """Simulate a mouse down event occurring at a coordinate or UI element path"""
        payload = self._build_mouse_payload(x=x, y=y, path=path, mask=mask, button=button)
        return self._client.command(self._pump_name, "mouseDown", payload)

    def mouse_up(
        self,
        /,
        *,
        x: MOUSE_COORD_TYPE = None,
        y: MOUSE_COORD_TYPE = None,
        path: UI_PATH_TYPE = None,
        mask: MASK_TYPE = None,
        button: str,
    ) -> Awaitable[Dict]:
        """Simulate a mouse up event occurring at a coordinate or UI element path"""
        payload = self._build_mouse_payload(x=x, y=y, path=path, mask=mask, button=button)
        return self._client.command(self._pump_name, "mouseUp", payload)

    async def mouse_click(
        self,
        /,
        *,
        x: MOUSE_COORD_TYPE = None,
        y: MOUSE_COORD_TYPE = None,
        path: UI_PATH_TYPE = None,
        mask: MASK_TYPE = None,
        button: str,
        sleep_time: float = 0.0,
    ) -> Dict:
        """Simulate a mouse down and immediately following mouse up event"""
        # We're going to ignore the mouseDown response, so use void_command instead.
        # Most side effects are actually executed on mouseUp.
        await self.mouse_down(x=x, y=y, path=path, mask=mask, button=button)
        if sleep_time:
            await asyncio.sleep(sleep_time)
        return await self.mouse_up(x=x, y=y, path=path, mask=mask, button=button)

    def mouse_move(
        self, /, *, x: MOUSE_COORD_TYPE = None, y: MOUSE_COORD_TYPE = None, path: UI_PATH_TYPE = None
    ) -> Awaitable[Dict]:
        """Move the mouse to the coordinates or path specified"""
        payload = self._build_mouse_payload(x=x, y=y, path=path, mask=None)
        return self._client.command(self._pump_name, "mouseMove", payload)

    def mouse_scroll(self, clicks: int) -> None:
        """Act as if the scroll wheel has been moved `clicks` amount. May be negative"""
        self._client.command(self._pump_name, "mouseScroll", {"clicks": clicks})


class LLUIAPI(LEAPAPIWrapper):
    PUMP_NAME = "UI"

    def call(self, function: str, parameter: Any = None) -> None:
        """
        Invoke the `function` operation as if from a menu or button click, passing `parameter`

        Can call most things registered through `LLUICtrl::CommitCallbackRegistry`.
        """
        self._client.void_command(self._pump_name, "call", {"function": function, "parameter": parameter})

    def get_value(self, path: UI_PATH_TYPE) -> Awaitable[Any]:
        """For the UI control identified by `path`, return the current value in `value`"""
        resp_fut = self._client.command(self._pump_name, "getValue", {"path": str(path)})
        return _data_unwrapper(resp_fut, "value")


class LLCommandDispatcherAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLCommandDispatcher"

    def dispatch(
        self,
        cmd: str,
        /,
        *,
        params: Optional[Collection[str]] = None,
        query: Optional[Dict[str, str]] = None,
        trusted: bool = True,
    ) -> None:
        """Execute a command registered as an LLCommandHandler"""
        return self._client.void_command(
            self._pump_name,
            "dispatch",
            {
                "cmd": cmd,
                "params": params or [],
                "query": query or {},
                "trusted": trusted,
            },
        )

    def enumerate(self) -> Awaitable[Dict]:
        """Get map of registered LLCommandHandlers, containing name, key, and (e.g.) untrusted flag"""
        return self._client.command(self._pump_name, "enumerate")


class LLViewerControlAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLViewerControl"

    def get(self, group: str, key: str) -> Awaitable[Any]:
        """
        Get value of a Control (config) key

        `group` can be one of "CrashSettings", "Global", "PerAccount", "Warnings".
        """
        return self._client.command(self._pump_name, "get", {"key": key, "group": group})

    def vars(self, group: str) -> Awaitable[List[Dict]]:
        """Return a list of dicts of controls in `group`"""
        resp_fut = self._client.command(self._pump_name, "vars", {"group": group})
        return _data_unwrapper(resp_fut, "vars")

    def set(self, group: str, key: str, value: Any) -> None:
        """
        Set a configuration value

        TODO: error handling based on "error" field in resp?
        """
        self._client.void_command(self._pump_name, "set", {"key": key, "group": group, "value": value})


class LLViewerWindowAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLViewerWindow"

    def save_snapshot(
        self,
        filename: Union[str, pathlib.Path],
        /,
        *,
        width: Optional[int] = None,  # Uses current dimensions if not specified
        height: Optional[int] = None,
        show_hud: bool = True,
        show_ui: bool = True,
        rebuild: bool = False,  # I guess rebuild the UI or not before snapshot
        snap_type: str = "COLOR",  # may be "DEPTH" or "COLOR"
    ) -> Awaitable[bool]:
        """Save a snapshot to the local disk"""
        extras = {}
        if width is not None:
            extras["width"] = width
        if height is not None:
            extras["height"] = height
        fut = self._client.command(
            self._pump_name,
            "saveSnapshot",
            {
                "filename": str(filename),
                "showhud": show_hud,
                "showui": show_ui,
                "rebuild": rebuild,
                "type": snap_type,
                **extras,
            },
        )
        return _data_unwrapper(fut, "ok")

    def request_reshape(self, width: int, height: int) -> None:
        """Request the window be resized to the specified dimensions"""
        self._client.void_command(self._pump_name, "requestReshape", {"w": width, "h": height})


class LLAgentAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLAgent"

    def look_at(
        self,
        /,
        *,
        obj_uuid: Optional[uuid.UUID] = None,
        position: Optional[Sequence[float]] = None,
        lookat_type: int = 8,
    ):
        """Look at either a specific `obj_uuid` or the closest object to `position`"""
        payload: Dict = {"type": lookat_type}
        if obj_uuid:
            payload["obj_uuid"] = obj_uuid
        elif position:
            payload["position"] = list(position)
        else:
            raise ValueError("Must specify either obj_uuid or position")
        self._client.void_command(self._pump_name, "lookAt", payload)

    def get_auto_pilot(self) -> Awaitable[Dict]:
        """Get information about the current state of the autopilot system"""
        return self._client.command(self._pump_name, "getAutoPilot", {})

    def get_agent_screen_pos(self, avatar_id: Optional[uuid.UUID] = None) -> Awaitable[Dict]:
        """Get where the specified agent is on the screen, uses current agent's ID if none provided"""
        payload = {}
        if avatar_id:
            payload["avatar_id"] = avatar_id
        return self._client.command(self._pump_name, "getAgentScreenPos", payload)

    def get_nearby_avatars(self, dist: Optional[float] = None) -> Awaitable[List[Dict]]:
        payload = {}
        if dist is not None:
            payload["dist"] = dist
        fut = self._client.command(self._pump_name, "getNearbyAvatarsList", payload)
        return _data_unwrapper(fut, "result")

    def get_nearby_objects(self, dist: Optional[float] = None) -> Awaitable[List[Dict]]:
        payload = {}
        if dist is not None:
            payload["dist"] = dist
        fut = self._client.command(self._pump_name, "getNearbyObjectsList", payload)
        return _data_unwrapper(fut, "result")

    def get_position(self) -> Awaitable[Dict]:
        """Get details about the agent's position"""
        return self._client.command(self._pump_name, "getPosition", {})

    def request_sit(
        self,
        obj_uuid: Optional[uuid.UUID] = None,
        position: Optional[Sequence[float]] = None,
    ) -> Awaitable:
        """Request to sit on obj_id, or object closest to position. Sits on ground if no args provided"""
        if position and obj_uuid is not None:
            raise ValueError("obj_uuid and position are mutually exclusive")

        params = {}
        if obj_uuid:
            params["obj_uuid"] = obj_uuid
        if position:
            params["position"] = list(position)
        return self._client.command(self._pump_name, "requestSit", params)

    def request_stand(self) -> None:
        self._client.void_command(self._pump_name, "requestStand", {})

    def request_teleport(
        self,
        region_name: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        z: Optional[int] = None,
        skip_confirmation: bool = True,
    ) -> None:
        """Request a teleport from the system, (x,y,z) are global if region_name unspecified"""
        have_coords = all(_ is not None for _ in (x, y, z))
        if not region_name and not have_coords:
            raise ValueError("region_name or (x,y,z) is required")

        params: Dict = {"skip_confirmation": skip_confirmation}
        if region_name:
            params["regionname"] = region_name
        if have_coords:
            params["x"] = x
            params["y"] = y
            params["z"] = z

        self._client.void_command(self._pump_name, "requestTeleport", params)

    def get_id(self) -> Awaitable[uuid.UUID]:
        """Get the current agent's ID"""
        return _data_unwrapper(self._client.command(self._pump_name, "getID", {}), "id")

    def get_groups(self) -> Awaitable[List[Dict]]:
        return _data_unwrapper(self._client.command(self._pump_name, "getGroups", {}), "groups")

    def play_animation(self, item_id: uuid.UUID, inworld: bool = True) -> Awaitable:
        """Play an animation by item id"""
        return self._client.command(
            self._pump_name, "playAnimation", {"item_id": item_id, "inworld": inworld}
        )

    def stop_animation(self, item_id: uuid.UUID) -> Awaitable:
        """Stop an animation by item id"""
        return self._client.command(self._pump_name, "stopAnimation", {"item_id": item_id})

    def get_animation_info(self, item_id: uuid.UUID) -> Awaitable[Dict]:
        """Get information about an animation by item id"""
        return _data_unwrapper(
            self._client.command(self._pump_name, "getAnimationInfo", {"item_id": item_id}), "anim_info"
        )

    def set_camera_params(self, params: Dict) -> None:
        """Set camera parameters using LSL-like semantics"""
        self._client.void_command(self._pump_name, "setCameraParams", params)

    def set_follow_cam_active(self, active: bool) -> None:
        self._client.void_command(self._pump_name, "setFollowCamActive", {"active": active})

    def remove_camera_params(self) -> None:
        self._client.void_command(self._pump_name, "removeCameraParams", {})

    def request_touch(
        self,
        obj_uuid: Optional[uuid.UUID] = None,
        position: Optional[Sequence[float]] = None,
        face: int = 0,
    ) -> None:
        if not obj_uuid and not position:
            raise ValueError("Must specify either obj_uuid or position")
        params: Dict = {"face": face}
        if obj_uuid:
            params["obj_uuid"] = obj_uuid
        if position:
            params["position"] = list(position)
        self._client.void_command(self._pump_name, "requestTouch", params)

    def set_autorespond(self, enabled: bool) -> Awaitable[Dict]:
        """Set the Autorespond check and return the live value. LEAP: setAutorespond."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setAutorespond", {"enabled": enabled})
        )

    def set_unavailable(self, enabled: bool) -> Awaitable[Dict]:
        """Set the Unavailable check and return the live value. LEAP: setUnavailable."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setUnavailable", {"enabled": enabled})
        )

    def set_autorespond_reply(self, message: str) -> Awaitable[Dict]:
        """Set the Autorespond reply text and return the live message. LEAP: setAutorespondReply."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setAutorespondReply", {"message": message})
        )

    def set_unavailable_reply(self, message: str) -> Awaitable[Dict]:
        """Set the Unavailable reply text and return the stored text. LEAP: setUnavailableReply."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setUnavailableReply", {"message": message})
        )

    def get_rlv_saved(self) -> Awaitable[Dict]:
        """Return the saved RestrainedLove setting. LEAP: getRlvSaved."""
        return _viewer_reply(self._client.command(self._pump_name, "getRlvSaved", {}))

    def get_rlv_live(self) -> Awaitable[Dict]:
        """Return the live RLV enable flag. LEAP: getRlvLive."""
        return _viewer_reply(self._client.command(self._pump_name, "getRlvLive", {}))

    def set_rlv_saved(self, enabled: bool) -> Awaitable[Dict]:
        """Write the saved RestrainedLove setting and return the saved value. LEAP: setRlvSaved."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setRlvSaved", {"enabled": enabled})
        )


class LLFloaterRegAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLFloaterReg"

    def get_build_map(self) -> Awaitable[Dict]:
        """Get a map of floater names and their XUI xml files"""
        return self._client.command(self._pump_name, "getBuildMap", {})

    def show_instance(self, name: str, key: Any = None, focus: bool = False) -> None:
        """
        Show an instance of a floater

        `key` may contain specific data to bootstrap creating the floater, for
        example an item ID.
        """
        self._client.void_command(
            self._pump_name,
            "showInstance",
            {
                "name": name,
                "key": key,
                "focus": focus,
            },
        )

    def hide_instance(self, name: str, key: Any = None) -> None:
        """Hide an instance of a floater"""
        self._client.void_command(
            self._pump_name,
            "hideInstance",
            {
                "name": name,
                "key": key,
            },
        )

    def toggle_instance(self, name: str, key: Any = None) -> None:
        """Toggle visibility of an instance of a floater"""
        self._client.void_command(
            self._pump_name,
            "toggleInstance",
            {
                "name": name,
                "key": key,
            },
        )

    def is_instance_visible(self, name: str, key: Any = None) -> Awaitable[bool]:
        """Return whether an instance was visible"""
        fut = self._client.command(
            self._pump_name,
            "instanceVisible",
            {
                "name": name,
                "key": key,
            },
        )
        return _data_unwrapper(fut, "visible")

    def click_button(self, name: str, button: str, key: Any = None) -> Awaitable[Dict]:
        """Click a button on an instance of a floater, potentially returning failure details"""
        return self._client.command(
            self._pump_name,
            "clickButton",
            {
                "name": name,
                "key": key,
                "button": button,
            },
        )


class LLURLDispatcherAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLUrlDispatcher"

    def dispatch(self, url: str, trusted: bool = True):
        """At startup time or on clicks in internal web browsers, teleport, open map, or run requested command."""
        self._client.void_command(self._pump_name, "dispatch", {"url": url, "trusted": trusted})

    def dispatch_right_click(self, url: str):
        """Dispatch ["url"] as if from a right-click on a hot link."""
        self._client.void_command(self._pump_name, "dispatchRightClick", {"url": url})

    def dispatch_from_text_editor(self, url: str):
        """Dispatch ["url"] as if from an edit field"""
        self._client.void_command(self._pump_name, "dispatchFromTextEditor", {"url": url})


class LLFloaterAboutAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLFloaterAbout"

    def get_info(self) -> Awaitable[dict]:
        """Request an LLSD::Map containing information used to populate About box"""
        return self._client.command(self._pump_name, "getInfo")


class LLGestureAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLGesture"

    def get_active_gestures(self) -> Awaitable[list]:
        """
        Return information about the agent's available gestures

        Returns a list of dicts with the following dict values for each entry:
        ["name"]: name of the gesture, may be empty
        ["trigger"]: trigger string used to invoke via user chat, may be empty
        ["playing"]: true or false indicating the playing state
        """
        fut = self._client.command(self._pump_name, "getActiveGestures")
        return _data_unwrapper(fut, "gestures")

    def is_gesture_playing(self, gesture_id: uuid.UUID) -> Awaitable[bool]:
        fut = self._client.command(self._pump_name, "isGesturePlaying", {"id": gesture_id})
        return _data_unwrapper(fut, "playing")

    def start_gesture(self, gesture_id: uuid):
        self._client.void_command(self._pump_name, "startGesture", {"id": gesture_id})

    def stop_gesture(self, gesture_id: uuid):
        self._client.void_command(self._pump_name, "stopGesture", {"id": gesture_id})


class GroupChatAPI(LEAPAPIWrapper):
    PUMP_NAME = "GroupChat"

    def start_im(self, group_id: uuid.UUID) -> Awaitable:
        """Start an IM session for the specified group"""
        return self._client.command(self._pump_name, "startGroupChat", {"group_id": group_id})

    def end_im(self, group_id: uuid.UUID):
        """End an IM session with the specified group"""
        return self._client.command(self._pump_name, "leaveGroupChat", {"group_id": group_id})

    def send_im(self, group_id: uuid.UUID, message: str) -> Awaitable:
        """Send an IM to the specified group"""
        return self._client.command(
            self._pump_name, "sendGroupIM", {"group_id": group_id, "message": message}
        )


class LLChatBarAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLChatBar"

    def send_chat(self, message: str, channel: int = 0, chat_type: str = "normal"):
        """
        Send chat to the simulator

        :param message: chat message text [required]
        :param channel: chat channel number [default = 0]
        :param chat_type: "whisper", "normal", "shout" [default = "normal"]
        """
        self._client.void_command(
            self._pump_name, "sendChat", {"message": message, "channel": channel, "chat_type": chat_type}
        )


class LLAppViewerAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLAppViewer"

    def request_quit(self):
        self._client.void_command(self._pump_name, "requestQuit")

    def force_quit(self):
        self._client.void_command(self._pump_name, "forceQuit")

    def user_quit(self) -> Awaitable[Dict]:
        """Ask the viewer to quit through the File.Quit path. LEAP: userQuit."""
        return _viewer_reply(self._client.command(self._pump_name, "userQuit", {}))

    def continue_quit(
        self, continuation_id: uuid.UUID, arguments: Optional[Dict] = None
    ) -> Awaitable[Dict]:
        """Answer the bound ConfirmQuit. LEAP: continueQuit."""
        payload: Dict = {"continuation_id": continuation_id}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "continueQuit", payload))


class LLTeleportHandlerAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLTeleportHandler"

    def teleport(
        self,
        region_name: Optional[str] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        z: Optional[int] = None,
    ) -> None:
        have_coords = all(_ is not None for _ in (x, y, z))
        if not region_name and not have_coords:
            raise ValueError("region_name or (x,y,z) is required")

        params = {}
        if region_name:
            params["regionname"] = region_name
        if have_coords:
            params["x"] = x
            params["y"] = y
            params["z"] = z

        self._client.void_command(self._pump_name, "teleport", params)


class LLAppearanceAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLAppearance"

    def wear_outfit(
        self,
        folder_id: Optional[uuid.UUID] = None,
        folder_name: Optional[str] = None,
        append: bool = False,
    ) -> Awaitable:
        params: Dict = {"append": append}
        if folder_id:
            params["folder_id"] = folder_id
        if folder_name:
            params["folder_name"] = folder_name
        return self._client.command(self._pump_name, "wearOutfit", params)

    def wear_items(self, item_ids: Sequence[uuid.UUID], replace: bool = False) -> None:
        self._client.void_command(
            self._pump_name, "wearItems", {"items_id": list(item_ids), "replace": replace}
        )

    def detach_items(self, item_ids: Sequence[uuid.UUID], replace: bool = False) -> None:
        self._client.void_command(
            self._pump_name, "detachItems", {"items_id": list(item_ids), "replace": replace}
        )

    def get_outfits_list(self) -> Awaitable[Dict[str, str]]:
        return _data_unwrapper(self._client.command(self._pump_name, "getOutfitsList", {}), "outfits")

    def get_outfit_items(self, outfit_id: uuid.UUID) -> Awaitable[Dict[str, dict]]:
        return _data_unwrapper(
            self._client.command(self._pump_name, "getOutfitItems", {"outfit_id": outfit_id}),
            "items",
        )


class LLInventoryAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLInventory"
    MAX_UI_STATE_ROWS = 100

    FILTER_LINKS_TYPE = Literal[
        "INCLUDE_LINKS",
        "EXCLUDE_LINKS",
        "ONLY_LINKS",
    ]

    def get_items_info(self, item_ids: Sequence[uuid.UUID]) -> Awaitable[Dict[str, Dict[str, Dict]]]:
        """Look up info about inventory items and/or folders by UUID."""
        fut = self._client.command(self._pump_name, "getItemsInfo", {"item_ids": list(item_ids)})
        return _response_handler(fut)

    def get_folder_type_names(self) -> Awaitable[List[str]]:
        """Get the list of folder type names usable with `get_basic_folder_id`."""
        return _data_unwrapper(self._client.command(self._pump_name, "getFolderTypeNames", {}), "names")

    def get_asset_type_names(self) -> Awaitable[List[str]]:
        """Get the list of asset type names usable as the `asset_type` filter."""
        return _data_unwrapper(self._client.command(self._pump_name, "getAssetTypeNames", {}), "names")

    def get_basic_folder_id(self, folder_type_name: str) -> Awaitable[uuid.UUID]:
        """Get the UUID of a basic folder by its type name (e.g. "Textures", "My outfits")."""
        return _data_unwrapper(
            self._client.command(self._pump_name, "getBasicFolderID", {"ft_name": folder_type_name}),
            "id",
        )

    def get_direct_descendants(self, folder_id: uuid.UUID) -> Awaitable[Dict[str, Dict[str, Dict]]]:
        """Get the direct descendants of a folder."""
        fut = self._client.command(self._pump_name, "getDirectDescendants", {"folder_id": folder_id})
        return _response_handler(fut)

    def collect_descendants_if(
        self,
        folder_id: uuid.UUID,
        /,
        *,
        name: Optional[str] = None,
        desc: Optional[str] = None,
        asset_type: Optional[str] = None,
        limit: Optional[int] = None,
        filter_links: Optional[FILTER_LINKS_TYPE] = None,
    ) -> Awaitable[Dict[str, Dict[str, Dict]]]:
        """
        Recursively collect descendants of `folder_id` matching the given filters.

        - `name`: substring match against object name.
        - `desc`: substring match against item description (excludes categories when set).
        - `asset_type`: asset type name (see `get_asset_type_names`).
        - `limit`: max items returned (default unlimited).
        - `filter_links`: one of "INCLUDE_LINKS" (default), "EXCLUDE_LINKS", "ONLY_LINKS".
        """
        payload: Dict = {"folder_id": folder_id}
        if name is not None:
            payload["name"] = name
        if desc is not None:
            payload["desc"] = desc
        if asset_type is not None:
            payload["type"] = asset_type
        if limit is not None:
            payload["limit"] = limit
        if filter_links is not None:
            payload["filter_links"] = filter_links
        fut = self._client.command(self._pump_name, "collectDescendantsIf", payload)
        return _response_handler(fut)

    def get_ui_state(
        self, max_rows: int = MAX_UI_STATE_ROWS, cursor: Optional[str] = None
    ) -> Awaitable[Dict]:
        """Return bounded live inventory UI state. LEAP: getUIState."""
        if not 1 <= max_rows <= self.MAX_UI_STATE_ROWS:
            raise ValueError(f"max_rows must be between 1 and {self.MAX_UI_STATE_ROWS}")
        payload: Dict = {"max_rows": max_rows}
        if cursor is not None:
            payload["cursor"] = cursor
        return _viewer_reply(self._client.command(self._pump_name, "getUIState", payload))

    def get_root(self) -> Awaitable[Dict]:
        """Return the user Inventory root UUID. LEAP: getRoot."""
        return _viewer_reply(self._client.command(self._pump_name, "getRoot", {}))

    def get_user_items_info(self, item_ids: Sequence[uuid.UUID]) -> Awaitable[Dict]:
        """Return scoped user-Inventory info for the given UUIDs. LEAP: getUserItemsInfo."""
        return _viewer_reply(
            self._client.command(self._pump_name, "getUserItemsInfo", {"item_ids": list(item_ids)})
        )

    def get_user_direct_descendants(
        self,
        folder_id: uuid.UUID,
        /,
        *,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> Awaitable[Dict]:
        """Return a bounded page of scoped user-Inventory children. LEAP: getUserDirectDescendants."""
        payload: Dict = {"folder_id": folder_id}
        if limit is not None:
            payload["limit"] = limit
        if cursor is not None:
            payload["cursor"] = cursor
        return _viewer_reply(self._client.command(self._pump_name, "getUserDirectDescendants", payload))

    def expand_folder(self, folder_id: uuid.UUID) -> Awaitable[Dict]:
        """Expand one folder. LEAP: expandFolder."""
        return _viewer_reply(self._client.command(self._pump_name, "expandFolder", {"folder_id": folder_id}))

    def collapse_folder(self, folder_id: uuid.UUID) -> Awaitable[Dict]:
        """Collapse one folder. LEAP: collapseFolder."""
        return _viewer_reply(
            self._client.command(self._pump_name, "collapseFolder", {"folder_id": folder_id})
        )

    def select_objects(self, object_ids: Sequence[uuid.UUID]) -> Awaitable[Dict]:
        """Replace selection. LEAP: selectObjects."""
        return _viewer_reply(
            self._client.command(self._pump_name, "selectObjects", {"object_ids": list(object_ids)})
        )

    def add_to_selection(self, object_ids: Sequence[uuid.UUID]) -> Awaitable[Dict]:
        """Add to selection. LEAP: addToSelection."""
        return _viewer_reply(
            self._client.command(self._pump_name, "addToSelection", {"object_ids": list(object_ids)})
        )

    def remove_from_selection(self, object_ids: Sequence[uuid.UUID]) -> Awaitable[Dict]:
        """Remove from selection. LEAP: removeFromSelection."""
        return _viewer_reply(
            self._client.command(self._pump_name, "removeFromSelection", {"object_ids": list(object_ids)})
        )

    def set_filter(self, filter_text: str) -> Awaitable[Dict]:
        """Set the filter on the active inventory tab. LEAP: setFilter."""
        return _viewer_reply(self._client.command(self._pump_name, "setFilter", {"filter": filter_text}))

    def set_tab(self, tab: str) -> Awaitable[Dict]:
        """Select Inventory, Recent, Worn, or Favorites. LEAP: setTab."""
        return _viewer_reply(self._client.command(self._pump_name, "setTab", {"tab": tab}))

    def get_load_state(
        self,
        /,
        *,
        folder_id: Optional[uuid.UUID] = None,
        item_id: Optional[uuid.UUID] = None,
    ) -> Awaitable[Dict]:
        """Report folder, item, and user-inventory load state. LEAP: getLoadState."""
        payload: Dict = {}
        if folder_id is not None:
            payload["folder_id"] = folder_id
        if item_id is not None:
            payload["item_id"] = item_id
        return _viewer_reply(self._client.command(self._pump_name, "getLoadState", payload))

    def set_sort(
        self,
        /,
        *,
        sort_by: Optional[str] = None,
        folders_always_by_name: Optional[bool] = None,
        system_folders_to_top: Optional[bool] = None,
    ) -> Awaitable[Dict]:
        """Set sort flags to the requested values. LEAP: setSort."""
        payload: Dict = {}
        if sort_by is not None:
            payload["sort_by"] = sort_by
        if folders_always_by_name is not None:
            payload["folders_always_by_name"] = folders_always_by_name
        if system_folders_to_top is not None:
            payload["system_folders_to_top"] = system_folders_to_top
        return _viewer_reply(self._client.command(self._pump_name, "setSort", payload))

    def open_menu(self, menu: Optional[str] = None) -> Awaitable[Dict]:
        """Open the real context, gear, or Add menu. LEAP: openMenu."""
        payload: Dict = {}
        if menu is not None:
            payload["menu"] = menu
        return _viewer_reply(self._client.command(self._pump_name, "openMenu", payload))

    def get_context_actions(self, menu_token: str) -> Awaitable[Dict]:
        """Read the open real menu bound to that token. LEAP: getContextActions."""
        return _viewer_reply(
            self._client.command(self._pump_name, "getContextActions", {"menu_token": menu_token})
        )

    def invoke_context_action(
        self, menu_token: str, action_id: str, arguments: Optional[Dict] = None
    ) -> Awaitable[Dict]:
        """Commit one enabled item on the bound menu. LEAP: invokeContextAction."""
        payload: Dict = {"menu_token": menu_token, "action_id": action_id}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "invokeContextAction", payload))

    def close_menu(self, menu_token: Optional[str] = None) -> Awaitable[Dict]:
        """Close the open menu. LEAP: closeMenu."""
        payload: Dict = {}
        if menu_token is not None:
            payload["menu_token"] = menu_token
        return _viewer_reply(self._client.command(self._pump_name, "closeMenu", payload))

    def continue_action(
        self, continuation_id: uuid.UUID, arguments: Optional[Dict] = None
    ) -> Awaitable[Dict]:
        """Answer a prompt owned by an inventory command. LEAP: continueAction."""
        payload: Dict = {"continuation_id": continuation_id}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "continueAction", payload))

    def rename_object(
        self, object_id: uuid.UUID, name: str, arguments: Optional[Dict] = None
    ) -> Awaitable[Dict]:
        """Rename one inventory object. LEAP: renameObject."""
        payload: Dict = {"object_id": object_id, "name": name}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "renameObject", payload))

    def create_folder(
        self,
        name: str,
        folder_id: Optional[uuid.UUID] = None,
        arguments: Optional[Dict] = None,
    ) -> Awaitable[Dict]:
        """Create a folder. LEAP: createFolder."""
        payload: Dict = {"name": name}
        if folder_id is not None:
            payload["folder_id"] = folder_id
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "createFolder", payload))

    def delete_selection(self, arguments: Optional[Dict] = None) -> Awaitable[Dict]:
        """Delete the current selection. LEAP: deleteSelection."""
        payload: Dict = {}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "deleteSelection", payload))

    def copy_selection(self, arguments: Optional[Dict] = None) -> Awaitable[Dict]:
        """Commit Copy on the current selection. LEAP: copySelection."""
        payload: Dict = {}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "copySelection", payload))

    def cut_selection(self, arguments: Optional[Dict] = None) -> Awaitable[Dict]:
        """Commit Cut on the current selection. LEAP: cutSelection."""
        payload: Dict = {}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "cutSelection", payload))

    def paste_into(self, folder_id: uuid.UUID, arguments: Optional[Dict] = None) -> Awaitable[Dict]:
        """Commit Paste into the destination folder. LEAP: pasteInto."""
        payload: Dict = {"folder_id": folder_id}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "pasteInto", payload))

    def paste_link_into(self, folder_id: uuid.UUID, arguments: Optional[Dict] = None) -> Awaitable[Dict]:
        """Commit Paste As Link into the destination folder. LEAP: pasteLinkInto."""
        payload: Dict = {"folder_id": folder_id}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "pasteLinkInto", payload))

    def protect_folder(self, folder_id: uuid.UUID, arguments: Optional[Dict] = None) -> Awaitable[Dict]:
        """Commit Protect on a folder. LEAP: protectFolder."""
        payload: Dict = {"folder_id": folder_id}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "protectFolder", payload))

    def unprotect_folder(self, folder_id: uuid.UUID, arguments: Optional[Dict] = None) -> Awaitable[Dict]:
        """Commit Unprotect on a folder. LEAP: unprotectFolder."""
        payload: Dict = {"folder_id": folder_id}
        if arguments is not None:
            payload["arguments"] = arguments
        return _viewer_reply(self._client.command(self._pump_name, "unprotectFolder", payload))

    def get_permissions(self, object_id: uuid.UUID) -> Awaitable[Dict]:
        """Read modify, copy, and transfer flags. LEAP: getPermissions."""
        return _viewer_reply(
            self._client.command(self._pump_name, "getPermissions", {"object_id": object_id})
        )

    def open_panel(self) -> Awaitable[Dict]:
        """Open the default inventory floater. LEAP: openPanel."""
        return _viewer_reply(self._client.command(self._pump_name, "openPanel", {}))

    def resolve_link(self, object_id: uuid.UUID) -> Awaitable[Dict]:
        """Resolve one inventory link. LEAP: resolveLink."""
        return _viewer_reply(self._client.command(self._pump_name, "resolveLink", {"object_id": object_id}))

    def get_link_replace_state(self) -> Awaitable[Dict]:
        """Return live Replace Links floater state. LEAP: getLinkReplaceState."""
        return _viewer_reply(self._client.command(self._pump_name, "getLinkReplaceState", {}))

    def set_link_replace_source(self, item_id: uuid.UUID) -> Awaitable[Dict]:
        """Assign one user-inventory item as the Replace Links source. LEAP: setLinkReplaceSource."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setLinkReplaceSource", {"item_id": item_id})
        )

    def set_link_replace_target(self, item_id: uuid.UUID) -> Awaitable[Dict]:
        """Assign one user-inventory item as the Replace Links target. LEAP: setLinkReplaceTarget."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setLinkReplaceTarget", {"item_id": item_id})
        )

    def set_link_replace_delete_only(self, enabled: bool) -> Awaitable[Dict]:
        """Set the Replace Links delete-only check. LEAP: setLinkReplaceDeleteOnly."""
        return _viewer_reply(
            self._client.command(self._pump_name, "setLinkReplaceDeleteOnly", {"enabled": enabled})
        )

    def refresh_link_replace(self) -> Awaitable[Dict]:
        """Refresh the Replace Links count. LEAP: refreshLinkReplace."""
        return _viewer_reply(self._client.command(self._pump_name, "refreshLinkReplace", {}))

    def start_link_replace(self) -> Awaitable[Dict]:
        """Commit Start on the Replace Links floater. LEAP: startLinkReplace."""
        return _viewer_reply(self._client.command(self._pump_name, "startLinkReplace", {}))

    def stop_link_replace(self) -> Awaitable[Dict]:
        """Commit Stop on the Replace Links floater. LEAP: stopLinkReplace."""
        return _viewer_reply(self._client.command(self._pump_name, "stopLinkReplace", {}))


class LLPanelLoginAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLPanelLogin"

    def commit_login(self) -> Awaitable[Dict]:
        """Commit the live Log In button. LEAP: commitLogin."""
        return _viewer_reply(self._client.command(self._pump_name, "commitLogin", {}))


class LLStartUpAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLStartUp"

    def post_startup_state(self) -> None:
        """Refresh StartupState listeners. The shipped command sends no reply."""
        self._client.void_command(self._pump_name, "postStartupState", {})

    def get_startup_state(self) -> Awaitable[Dict]:
        """Read the current viewer StartupState. LEAP: getStartupState."""
        return _viewer_reply(self._client.command(self._pump_name, "getStartupState", {}))

    def wait_ready(self, timeout_seconds: Optional[float] = None) -> Awaitable[Dict]:
        """Wait until the viewer reports STATE_STARTED. LEAP: waitReady."""
        payload: Dict = {}
        if timeout_seconds is not None:
            payload["timeout_seconds"] = timeout_seconds
        return _viewer_reply(self._client.command(self._pump_name, "waitReady", payload))


class LLNotificationsAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLNotifications"

    def list_channel_notifications(self, channel: str = "Visible") -> Awaitable[Dict]:
        """List notifications on one channel. LEAP: listChannelNotifications."""
        return _viewer_reply(
            self._client.command(self._pump_name, "listChannelNotifications", {"channel": channel})
        )

    def respond_with_reply(self, notification_id: uuid.UUID, response: Dict) -> Awaitable[Dict]:
        """Respond to a notification and wait for the viewer reply. LEAP: respondWithReply."""
        return _viewer_reply(
            self._client.command(
                self._pump_name,
                "respondWithReply",
                {"uuid": notification_id, "response": response},
            )
        )


class LLStatsAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLStats"

    def get_perf_data(self) -> Awaitable[Dict]:
        """Get a snapshot of the viewer's performance statistics"""
        return _data_unwrapper(self._client.command(self._pump_name, "getPerfData"), "stats")


class LLMediaAPI(LEAPAPIWrapper):
    PUMP_NAME = "LLMediaAPI"

    def get_plugins_list(self) -> Awaitable[Dict]:
        return self._client.command(self._pump_name, "getPluginsList")

    def get_media_info(self, path: str) -> Awaitable[Dict]:
        return self._client.command(self._pump_name, "getMediaInfo", {"path": path})

    def get_media_text(self, path: str) -> Awaitable[Dict]:
        return self._client.command(self._pump_name, "getMediaText", {"path": path})


__all__ = [
    "CommandAPI",
    "LLUIAPI",
    "LLAgentAPI",
    "LLWindowAPI",
    "LLViewerControlAPI",
    "LLViewerWindowAPI",
    "LLCommandDispatcherAPI",
    "LLFloaterRegAPI",
    "LLURLDispatcherAPI",
    "LLFloaterAboutAPI",
    "LLGestureAPI",
    "GroupChatAPI",
    "LLChatBarAPI",
    "LLAppViewerAPI",
    "LLTeleportHandlerAPI",
    "LLAppearanceAPI",
    "LLInventoryAPI",
    "LLPanelLoginAPI",
    "LLStartUpAPI",
    "LLNotificationsAPI",
    "LLStatsAPI",
    "LLMediaAPI",
    "LEAPAPIWrapper",
]
