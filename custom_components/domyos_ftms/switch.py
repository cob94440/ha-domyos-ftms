"""Switch platform (BLE Pause) for Domyos FTMS."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DomyosFTMSCoordinator
from .entity import DomyosFTMSEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Domyos FTMS BLE pause switch."""
    coordinator: DomyosFTMSCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DomyosBlePauseSwitch(coordinator)])


class DomyosBlePauseSwitch(DomyosFTMSEntity, SwitchEntity):
    """Pause BLE auto-connect so Kinomap/Zwift can connect to the machine."""

    _attr_name = "Pause BLE (libérer pour appli)"
    _attr_icon = "mdi:bluetooth-off"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "ble_pause")

    @property
    def is_on(self) -> bool:
        return self.coordinator.ble_paused

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_ble_paused(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_ble_paused(False)
