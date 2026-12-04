"""Setup of the Beifahrer-Kino integration.

1. Home Assistant asks Beifahrer-Kino for a pairing and shows a QR code and a short code.
2. The owner scans the QR code with the phone (signed in to Beifahrer-Kino) and confirms,
   or types the code in the car.
3. A tap on "Submit" collects the key. Then "Configure" picks the devices the car may switch.
"""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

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
    DEFAULT_SERVER,
    DOMAIN,
)

TIMEOUT = aiohttp.ClientTimeout(total=20)


class BeifahrerKinoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Pair this Home Assistant with Beifahrer-Kino by QR code."""

    VERSION = 1

    def __init__(self) -> None:
        self._req: dict[str, Any] | None = None

    async def _post(self, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        session = async_get_clientsession(self.hass)
        async with session.post(f"{DEFAULT_SERVER}{path}", json=body, timeout=TIMEOUT, allow_redirects=False) as resp:
            try:
                data = await resp.json(content_type=None)
            except ValueError:
                data = {}
            return resp.status, data if isinstance(data, dict) else {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        try:
            status, data = await self._post("/api/ha/request", {"name": self.hass.config.location_name})
        except (aiohttp.ClientError, TimeoutError):
            return self.async_abort(reason="cannot_connect")
        if status != 200 or not data.get("id") or not data.get("code"):
            return self.async_abort(reason="cannot_connect")
        self._req = data
        return await self.async_step_pair()

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        assert self._req is not None
        if user_input is not None:
            try:
                status, data = await self._post("/api/ha/request/poll", {"id": self._req["id"]})
            except (aiohttp.ClientError, TimeoutError):
                status, data = 0, {}
            if status == 200 and data.get("status") == "ok" and isinstance(data.get("key"), str):
                return self.async_create_entry(
                    title="Beifahrer-Kino",
                    data={CONF_SERVER: DEFAULT_SERVER, CONF_KEY: data["key"]},
                    options={CONF_ENTITIES: []},
                )
            if status == 404:
                return self.async_abort(reason="expired")
            errors["base"] = "not_confirmed" if status == 200 else "cannot_connect"
        qr = str(self._req.get("qr", ""))
        if not qr.startswith("data:image/png;base64,"):
            qr = ""
        return self.async_show_form(
            step_id="pair",
            data_schema=vol.Schema({}),
            errors=errors,
            description_placeholders={
                "qr": f"![QR-Code]({qr})" if qr else "",
                "code": str(self._req.get("code", "")),
                "url": str(self._req.get("url", "")),
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BeifahrerKinoOptionsFlow()


class BeifahrerKinoOptionsFlow(OptionsFlow):
    """Labels and/or single devices the car may see, the car for "near home", safety and log."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            data = {
                CONF_LABELS: user_input.get(CONF_LABELS, []),
                CONF_ENTITIES: user_input.get(CONF_ENTITIES, []),
                CONF_RADIUS: int(user_input.get(CONF_RADIUS, DEFAULT_RADIUS)),
                CONF_GUARD: bool(user_input.get(CONF_GUARD, False)),
                CONF_LOGBOOK: bool(user_input.get(CONF_LOGBOOK, True)),
            }
            if user_input.get(CONF_TRACKER):
                data[CONF_TRACKER] = user_input[CONF_TRACKER]
            return self.async_create_entry(data=data)
        o = self.config_entry.options
        tracker = vol.Optional(CONF_TRACKER, description={"suggested_value": o.get(CONF_TRACKER)})
        schema = vol.Schema(
            {
                vol.Optional(CONF_LABELS, default=o.get(CONF_LABELS, [])): selector.LabelSelector(
                    selector.LabelSelectorConfig(multiple=True)
                ),
                vol.Optional(CONF_ENTITIES, default=o.get(CONF_ENTITIES, [])): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=list(ACTIONS), multiple=True)
                ),
                tracker: selector.EntitySelector(selector.EntitySelectorConfig(domain=["device_tracker", "person"])),
                vol.Optional(CONF_RADIUS, default=o.get(CONF_RADIUS, DEFAULT_RADIUS)): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=50, max=5000, step=50, unit_of_measurement="m", mode=selector.NumberSelectorMode.BOX)
                ),
                vol.Optional(CONF_GUARD, default=o.get(CONF_GUARD, False)): selector.BooleanSelector(),
                vol.Optional(CONF_LOGBOOK, default=o.get(CONF_LOGBOOK, True)): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
