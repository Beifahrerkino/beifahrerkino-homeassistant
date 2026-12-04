"""Beifahrer-Kino: switch chosen Home Assistant devices from the car.

Home Assistant dials out to the Beifahrer-Kino server (WebSocket, own key), so
nothing at home has to be reachable from the internet. Only the devices ticked
in the options are shown to the car, and only a short list of actions per kind
of device is carried out (const.ACTIONS).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import ACTIONS, CONF_ENTITIES, CONF_KEY, CONF_LABELS, CONF_SERVER

_LOGGER = logging.getLogger(__name__)
VERSION = "0.2.0"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    link = Link(hass, entry)
    entry.runtime_data = link
    entry.async_on_unload(entry.add_update_listener(_options_changed))
    entry.async_create_background_task(hass, link.run(), "beifahrerkino_link")
    # a label given to (or taken from) a device or entity changes what the car sees, at once
    for event in (er.EVENT_ENTITY_REGISTRY_UPDATED, dr.EVENT_DEVICE_REGISTRY_UPDATED):
        entry.async_on_unload(hass.bus.async_listen(event, link.registry_changed))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await entry.runtime_data.stop()
    return True


async def _options_changed(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await entry.runtime_data.refresh()


class Link:
    """The connection to the Beifahrer-Kino server."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self._stopped = False
        self._unsub = None
        self._calls: list[float] = []
        self._sent: list[str] = []
        self._later = None

    @property
    def allowed(self) -> list[str]:
        """The ticked entities plus every entity that carries (or whose device carries) a chosen label."""
        ids = set(self.entry.options.get(CONF_ENTITIES, []))
        labels = set(self.entry.options.get(CONF_LABELS, []))
        if labels:
            ents = er.async_get(self.hass)
            devs = dr.async_get(self.hass)
            for ent in ents.entities.values():
                if ent.disabled_by or ent.hidden_by:
                    continue
                dev = devs.async_get(ent.device_id) if ent.device_id else None
                if labels & set(ent.labels) or (dev and labels & set(dev.labels)):
                    ids.add(ent.entity_id)
        return sorted(e for e in ids if e.split(".")[0] in ACTIONS)

    @callback
    def registry_changed(self, _event: Event) -> None:
        """Registry edits come in bursts: look once, a second later."""
        if self._later:
            self._later()
        async def _check(_now: Any) -> None:
            self._later = None
            if self.allowed != self._sent:
                await self.refresh()

        self._later = async_call_later(self.hass, 1, _check)

    def _area(self, entity_id: str) -> str | None:
        ent = er.async_get(self.hass).async_get(entity_id)
        if not ent:
            return None
        area_id = ent.area_id
        if not area_id and ent.device_id:
            dev = dr.async_get(self.hass).async_get(ent.device_id)
            area_id = dev.area_id if dev else None
        area = ar.async_get(self.hass).async_get_area(area_id) if area_id else None
        return area.name if area else None

    def _describe(self, entity_id: str) -> dict[str, Any]:
        st: State | None = self.hass.states.get(entity_id)
        return {
            "id": entity_id,
            "name": st.name if st else entity_id,
            "state": st.state if st else "unavailable",
            "dc": st.attributes.get("device_class") if st else None,
            "icon": st.attributes.get("icon") if st else None,
            "area": self._area(entity_id),
        }

    async def _send(self, msg: dict[str, Any]) -> None:
        if self.ws and not self.ws.closed:
            await self.ws.send_str(json.dumps(msg))

    def _watch(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self.allowed:
            self._unsub = async_track_state_change_event(self.hass, self.allowed, self._changed)

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if new is None:
            return
        self.entry.async_create_background_task(
            self.hass,
            self._send({"t": "state", "id": new.entity_id, "state": new.state, "name": new.name}),
            "beifahrerkino_state",
        )

    async def refresh(self) -> None:
        """The ticked devices changed: tell the server, watch the new ones."""
        self._watch()
        self._sent = self.allowed
        await self._send({"t": "entities", "entities": [self._describe(e) for e in self._sent]})

    async def _call(self, msg: dict[str, Any]) -> None:
        rid = msg.get("rid") if isinstance(msg.get("rid"), int) else None
        entity_id = msg.get("id") if isinstance(msg.get("id"), str) else ""
        action = msg.get("action") if isinstance(msg.get("action"), str) else ""
        domain = entity_id.split(".")[0]
        # a brake in case the server ever went wrong: at most 30 actions a minute
        now = time.monotonic()
        self._calls = [t for t in self._calls if now - t < 60]
        if len(self._calls) >= 30:
            await self._send({"t": "result", "rid": rid, "ok": False, "error": "Zu viele Befehle – kurz warten"})
            return
        self._calls.append(now)
        # only the ticked devices, only the actions of const.ACTIONS, only the device itself as target
        if entity_id not in self.allowed or action not in ACTIONS.get(domain, set()):
            _LOGGER.warning("Beifahrer-Kino: abgelehnt %s %s", action, entity_id)
            await self._send({"t": "result", "rid": rid, "ok": False, "error": "In Home Assistant nicht freigegeben"})
            return
        try:
            await self.hass.services.async_call(domain, action, {"entity_id": entity_id}, blocking=True)
        except Exception as err:  # noqa: BLE001 – the car gets a message instead
            _LOGGER.warning("Beifahrer-Kino: %s %s fehlgeschlagen: %s", action, entity_id, err)
            await self._send({"t": "result", "rid": rid, "ok": False, "error": str(err)[:200]})
            return
        _LOGGER.info("Beifahrer-Kino: %s %s", action, entity_id)
        await self._send({"t": "result", "rid": rid, "ok": True})

    async def run(self) -> None:
        session = async_get_clientsession(self.hass)
        server = self.entry.data[CONF_SERVER]
        url = ("wss://" + server[8:] if server.startswith("https://") else "ws://" + server[7:]) + "/stream/ha"
        wait = 5
        while not self._stopped:
            try:
                async with session.ws_connect(
                    url,
                    headers={"Authorization": f"Bearer {self.entry.data[CONF_KEY]}"},
                    heartbeat=30,
                    max_msg_size=64 * 1024,
                    timeout=aiohttp.ClientWSTimeout(ws_close=10),
                ) as ws:
                    self.ws = ws
                    wait = 5
                    self._watch()
                    self._sent = self.allowed
                    await self._send({
                        "t": "hello",
                        "v": VERSION,
                        "name": self.hass.config.location_name,
                        "entities": [self._describe(e) for e in self._sent],
                    })
                    _LOGGER.info("Beifahrer-Kino: verbunden")
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        try:
                            data = json.loads(msg.data)
                        except ValueError:
                            continue
                        if isinstance(data, dict) and data.get("t") == "call":
                            self.entry.async_create_background_task(self.hass, self._call(data), "beifahrerkino_call")
            except aiohttp.WSServerHandshakeError as err:
                if err.status == 403:
                    _LOGGER.error("Beifahrer-Kino: Schlüssel abgelehnt – bitte die Integration neu einrichten")
                    wait = 600
                else:
                    _LOGGER.debug("Beifahrer-Kino: Verbindung abgelehnt (%s)", err.status)
            except (aiohttp.ClientError, TimeoutError, OSError) as err:
                _LOGGER.debug("Beifahrer-Kino: keine Verbindung: %s", err)
            finally:
                self.ws = None
            if self._stopped:
                break
            await asyncio.sleep(wait)
            wait = min(wait * 2, 300) if wait < 600 else wait

    async def stop(self) -> None:
        self._stopped = True
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._later:
            self._later()
            self._later = None
        if self.ws and not self.ws.closed:
            await self.ws.close()
