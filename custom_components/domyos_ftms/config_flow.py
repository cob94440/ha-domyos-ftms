"""Config flow for Domyos FTMS."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_NAME
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_ADDRESS,
    CONF_MACHINE_TYPE,
    DOMAIN,
    FTMS_SERVICE_UUID,
    MACHINE_INDOOR_BIKE,
    MACHINE_ROWER,
    MACHINE_TREADMILL,
)
from .ftms_parser import detect_machine_type

MACHINE_TYPE_OPTIONS = [
    SelectOptionDict(value=MACHINE_INDOOR_BIKE, label="Vélo d'intérieur (EB900B)"),
    SelectOptionDict(value=MACHINE_TREADMILL, label="Tapis de course (T900D)"),
    SelectOptionDict(value=MACHINE_ROWER, label="Rameur (500B)"),
]

DEFAULT_NAMES = {
    MACHINE_INDOOR_BIKE: "Domyos EB900B",
    MACHINE_TREADMILL: "Domyos T900D",
    MACHINE_ROWER: "Domyos 500B",
}


class DomyosFTMSConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Domyos FTMS."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._detected_type: str = MACHINE_INDOOR_BIKE
        self._discovered_devices: dict[str, tuple[str, str]] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle Bluetooth FTMS auto-discovery."""
        await self.async_set_unique_id(discovery_info.address.upper())
        self._abort_if_unique_id_configured()

        self._discovery_info = discovery_info
        svc_data = discovery_info.service_data.get(FTMS_SERVICE_UUID)
        self._detected_type = detect_machine_type(svc_data) or MACHINE_INDOOR_BIKE

        self.context["title_placeholders"] = {
            "name": discovery_info.name
            or DEFAULT_NAMES.get(self._detected_type, discovery_info.address),
        }
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm Bluetooth discovery and let user pick name / machine type."""
        assert self._discovery_info is not None
        if user_input is not None:
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data={
                    CONF_ADDRESS: self._discovery_info.address.upper(),
                    CONF_MACHINE_TYPE: user_input[CONF_MACHINE_TYPE],
                },
            )

        default_name = DEFAULT_NAMES.get(
            self._detected_type, self._discovery_info.name or self._discovery_info.address
        )
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME, default=default_name): str,
                    vol.Required(
                        CONF_MACHINE_TYPE, default=self._detected_type
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=MACHINE_TYPE_OPTIONS,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
            description_placeholders={
                "address": self._discovery_info.address.upper()
            },
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual setup or selection from discovered FTMS devices."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            await self.async_set_unique_id(address)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data={
                    CONF_ADDRESS: address,
                    CONF_MACHINE_TYPE: user_input[CONF_MACHINE_TYPE],
                },
            )

        # Scan already-discovered FTMS devices to pre-fill address if one is awake
        default_address = ""
        default_type = MACHINE_INDOOR_BIKE
        for info in async_discovered_service_info(self.hass, connectable=True):
            if FTMS_SERVICE_UUID in info.service_uuids:
                addr = info.address.upper()
                if addr not in {
                    e.unique_id for e in self._async_current_entries()
                }:
                    default_address = addr
                    default_type = (
                        detect_machine_type(info.service_data.get(FTMS_SERVICE_UUID))
                        or MACHINE_INDOOR_BIKE
                    )
                    break

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS, default=default_address): str,
                    vol.Required(
                        CONF_NAME,
                        default=DEFAULT_NAMES.get(default_type, "Domyos FTMS"),
                    ): str,
                    vol.Required(
                        CONF_MACHINE_TYPE, default=default_type
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=MACHINE_TYPE_OPTIONS,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
        )
