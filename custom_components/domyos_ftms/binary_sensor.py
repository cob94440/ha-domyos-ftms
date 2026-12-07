"""Binary sensor platform for Domyos FTMS."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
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
    """Set up Domyos FTMS binary sensors."""
    coordinator: DomyosFTMSCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            DomyosWorkoutActiveBinarySensor(coordinator),
            DomyosConnectedBinarySensor(coordinator),
        ]
    )


class DomyosWorkoutActiveBinarySensor(DomyosFTMSEntity, BinarySensorEntity):
    """True while a workout is actively in progress."""

    _attr_name = "Séance en cours"
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_icon = "mdi:run-fast"

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "workout_active")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.get("workout_active"))


class DomyosConnectedBinarySensor(DomyosFTMSEntity, BinarySensorEntity):
    """True while BLE connection to the machine is active."""

    _attr_name = "Connecté BLE"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "connected")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.data.get("connected"))
