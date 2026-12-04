"""Beifahrer-Kino: switch chosen Home Assistant devices from the car.

Home Assistant dials out to the Beifahrer-Kino server (WebSocket, own key), so
nothing at home has to be reachable from the internet. Only the devices chosen in
the options (labels or single devices) are shown to the car, and only the actions
of const.ACTIONS are carried out – checked here, whatever the server asks.
"""

from __future__ import annotations

import asyncio
import base64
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
from homeassistant.util.location import distance

from .const import (
    ACTIONS,
    CONF_ENTITIES,
    CONF_GUARD,
    CONF_KEY,
    CONF_LABELS,
    CONF_LOGBOOK,
    CONF_RADIUS,
    CONF_SERVER,
    CONF_TRACKER,
    DEFAULT_RADIUS,
    LABELS_DE,
    RISKY_COVER_CLASSES,
    SAFE_ACTIONS,
)

_LOGGER = logging.getLogger(__name__)
VERSION = "0.3.0"
MAX_IMAGE = 900 * 1024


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


def _num(value: Any) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return round(v, 1)


class Link:
    """The connection to the Beifahrer-Kino server."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self._stopped = False
        self._unsub = None
        self._unsub_tracker = None
        self._calls: list[float] = []
        self._sent: list[str] = []
        self._later = None
        self._near: dict[str, Any] | None = None

    # ---------- what the car may see ----------
    @property
    def opts(self) -> dict[str, Any]:
        return dict(self.entry.options)

    @property
    def allowed(self) -> list[str]:
        """The ticked entities plus every entity that carries (or whose device carries) a chosen label."""
        ids = set(self.opts.get(CONF_ENTITIES, []))
        labels = set(self.opts.get(CONF_LABELS, []))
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

    def _attrs(self, st: State) -> dict[str, Any]:
        """Only a few numbers travel to the car – never the full attributes."""
        a = st.attributes
        domain = st.domain
        out: dict[str, Any] = {}
        if domain == "light":
            modes = a.get("supported_color_modes") or []
            if any(m != "onoff" for m in modes):
                b = a.get("brightness")
                out["brightness_pct"] = round(b / 255 * 100) if isinstance(b, (int, float)) else 0
        elif domain == "cover":
            if a.get("current_position") is not None:
                out["position"] = _num(a.get("current_position"))
        elif domain == "fan":
            if a.get("percentage") is not None:
                out["percentage"] = _num(a.get("percentage"))
        elif domain == "climate":
            for k in ("temperature", "current_temperature", "min_temp", "max_temp"):
                if a.get(k) is not None:
                    out[k] = _num(a.get(k))
            if a.get("target_temp_step") is not None:
                out["step"] = _num(a.get("target_temp_step"))
        elif domain == "sensor":
            unit = a.get("unit_of_measurement")
            if isinstance(unit, str):
                out["unit"] = unit[:12]
        return {k: v for k, v in out.items() if v is not None}

    def _describe(self, entity_id: str) -> dict[str, Any]:
        st: State | None = self.hass.states.get(entity_id)
        return {
            "id": entity_id,
            "name": st.name if st else entity_id,
            "state": st.state if st else "unavailable",
            "dc": st.attributes.get("device_class") if st else None,
            "area": self._area(entity_id),
            "attr": self._attrs(st) if st else {},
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
        if self._unsub_tracker:
            self._unsub_tracker()
            self._unsub_tracker = None
        tracker = self.opts.get(CONF_TRACKER)
        if tracker:
            self._unsub_tracker = async_track_state_change_event(self.hass, [tracker, "zone.home"], self._tracker_changed)

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if new is None:
            return
        self.entry.async_create_background_task(
            self.hass,
            self._send({"t": "state", "id": new.entity_id, "state": new.state, "name": new.name, "attr": self._attrs(new)}),
            "beifahrerkino_state",
        )

    # ---------- near home ----------
    def _near_now(self) -> dict[str, Any] | None:
        """Whether the chosen car/person is near home. Only this travels – never a position."""
        tracker = self.opts.get(CONF_TRACKER)
        if not tracker:
            return None
        st = self.hass.states.get(tracker)
        home = self.hass.states.get("zone.home")
        radius = float(self.opts.get(CONF_RADIUS, DEFAULT_RADIUS))
        dist: float | None = None
        if st and home:
            lat, lon = st.attributes.get("latitude"), st.attributes.get("longitude")
            hlat, hlon = home.attributes.get("latitude"), home.attributes.get("longitude")
            if None not in (lat, lon, hlat, hlon):
                dist = distance(lat, lon, hlat, hlon)
        near = bool(st and (st.state == "home" or (dist is not None and dist <= radius)))
        return {"near": near, "dist": round(dist / 100) * 100 if dist is not None else None, "guard": bool(self.opts.get(CONF_GUARD))}

    @callback
    def _tracker_changed(self, _event: Event[EventStateChangedData]) -> None:
        near = self._near_now()
        if near != self._near:
            self._near = near
            self.entry.async_create_background_task(self.hass, self._send({"t": "near", **(near or {"near": False})}), "beifahrerkino_near")

    async def refresh(self) -> None:
        """The chosen devices changed: tell the server, watch the new ones."""
        self._watch()
        self._sent = self.allowed
        await self._send({"t": "entities", "entities": [self._describe(e) for e in self._sent]})
        self._near = self._near_now()
        await self._send({"t": "near", **(self._near or {"near": False, "guard": False})})

    # ---------- what the car asks ----------
    def _risky(self, entity_id: str, action: str) -> bool:
        domain = entity_id.split(".")[0]
        if action in SAFE_ACTIONS:
            return False
        if domain == "lock":
            return True
        st = self.hass.states.get(entity_id)
        return domain == "cover" and bool(st) and st.attributes.get("device_class") in RISKY_COVER_CLASSES

    def _check(self, entity_id: str, action: str, data: Any) -> tuple[dict[str, Any] | None, str | None]:
        domain = entity_id.split(".")[0]
        if entity_id not in self.allowed or action not in ACTIONS.get(domain, {}):
            return None, "In Home Assistant nicht freigegeben"
        spec = ACTIONS[domain][action] or {}
        out: dict[str, Any] = {}
        for key, (lo, hi) in spec.items():
            if not isinstance(data, dict) or key not in data:
                continue
            value = data[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
                return None, "Wert außerhalb des Bereichs"
            out[key] = value
        if domain == "climate" and "temperature" in out:
            st = self.hass.states.get(entity_id)
            lo = _num(st.attributes.get("min_temp")) if st else None
            hi = _num(st.attributes.get("max_temp")) if st else None
            out["temperature"] = min(hi if hi is not None else 35, max(lo if lo is not None else 5, out["temperature"]))
        if spec and not out and action != "turn_on":
            return None, "Wert fehlt"
        if self.opts.get(CONF_GUARD) and self._risky(entity_id, action):
            near = self._near_now()
            if near is not None and not near["near"]:
                return None, "Nur in der Nähe von zu Hause erlaubt"
        return out, None

    def _brake(self) -> bool:
        """A brake in case the server ever went wrong: at most 30 actions a minute."""
        now = time.monotonic()
        self._calls = [t for t in self._calls if now - t < 60]
        if len(self._calls) >= 30:
            return True
        self._calls.append(now)
        return False

    async def _call(self, msg: dict[str, Any]) -> None:
        rid = msg.get("rid") if isinstance(msg.get("rid"), int) else None
        entity_id = msg.get("id") if isinstance(msg.get("id"), str) else ""
        action = msg.get("action") if isinstance(msg.get("action"), str) else ""
        if self._brake():
            await self._send({"t": "result", "rid": rid, "ok": False, "error": "Zu viele Befehle – kurz warten"})
            return
        data, err = self._check(entity_id, action, msg.get("data"))
        if err is not None:
            _LOGGER.warning("Beifahrer-Kino: abgelehnt %s %s (%s)", action, entity_id, err)
            await self._send({"t": "result", "rid": rid, "ok": False, "error": err})
            return
        domain = entity_id.split(".")[0]
        try:
            await self.hass.services.async_call(domain, action, {"entity_id": entity_id, **(data or {})}, blocking=True)
        except Exception as e:  # noqa: BLE001 – the car gets a message instead
            _LOGGER.warning("Beifahrer-Kino: %s %s fehlgeschlagen: %s", action, entity_id, e)
            await self._send({"t": "result", "rid": rid, "ok": False, "error": str(e)[:200]})
            return
        _LOGGER.info("Beifahrer-Kino: %s %s", action, entity_id)
        if self.opts.get(CONF_LOGBOOK, True) and self.hass.services.has_service("logbook", "log"):
            st = self.hass.states.get(entity_id)
            try:
                await self.hass.services.async_call("logbook", "log", {
                    "name": st.name if st else entity_id,
                    "message": f"{LABELS_DE.get(action, action)} über Beifahrer-Kino",
                    "entity_id": entity_id,
                    "domain": "beifahrerkino",
                })
            except Exception:  # noqa: BLE001 – the log is a bonus
                pass
        await self._send({"t": "result", "rid": rid, "ok": True})

    async def _snap(self, msg: dict[str, Any]) -> None:
        rid = msg.get("rid") if isinstance(msg.get("rid"), int) else None
        entity_id = msg.get("id") if isinstance(msg.get("id"), str) else ""
        if entity_id not in self.allowed or not entity_id.startswith("camera.") or self._brake():
            await self._send({"t": "snap", "rid": rid, "ok": False, "error": "Diese Kamera ist nicht freigegeben"})
            return
        from homeassistant.components.camera import async_get_image  # only when a camera is used

        try:
            image = await async_get_image(self.hass, entity_id, width=960)
            content = image.content
            if len(content) > MAX_IMAGE:
                image = await async_get_image(self.hass, entity_id, width=480)
                content = image.content
        except Exception as e:  # noqa: BLE001
            await self._send({"t": "snap", "rid": rid, "ok": False, "error": str(e)[:200]})
            return
        if len(content) > MAX_IMAGE:
            await self._send({"t": "snap", "rid": rid, "ok": False, "error": "Bild zu groß"})
            return
        await self._send({"t": "snap", "rid": rid, "ok": True, "type": image.content_type, "data": base64.b64encode(content).decode()})

    # ---------- the connection ----------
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
                    self._near = self._near_now()
                    await self._send({"t": "near", **(self._near or {"near": False, "guard": False})})
                    _LOGGER.info("Beifahrer-Kino: verbunden")
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        try:
                            data = json.loads(msg.data)
                        except ValueError:
                            continue
                        if not isinstance(data, dict):
                            continue
                        if data.get("t") == "call":
                            self.entry.async_create_background_task(self.hass, self._call(data), "beifahrerkino_call")
                        elif data.get("t") == "snap":
                            self.entry.async_create_background_task(self.hass, self._snap(data), "beifahrerkino_snap")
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
        for unsub in (self._unsub, self._unsub_tracker, self._later):
            if unsub:
                unsub()
        self._unsub = self._unsub_tracker = self._later = None
        if self.ws and not self.ws.closed:
            await self.ws.close()
