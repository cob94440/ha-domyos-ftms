"""Base entity for Domyos FTMS."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MACHINE_INDOOR_BIKE, MACHINE_ROWER, MACHINE_TREADMILL
from .coordinator import DomyosFTMSCoordinator

MODEL_LABELS = {
    MACHINE_INDOOR_BIKE: "Indoor Bike (FTMS)",
    MACHINE_TREADMILL: "Treadmill (FTMS)",
    MACHINE_ROWER: "Rower (FTMS)",
}


class DomyosFTMSEntity(CoordinatorEntity[DomyosFTMSCoordinator]):
    """Base entity linked to a Domyos FTMS device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: DomyosFTMSCoordinator, key: str) -> None:
        """Initialize base entity."""
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.address.replace(':', '').lower()}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            connections={(CONNECTION_BLUETOOTH, coordinator.address)},
            manufacturer="Domyos / Decathlon",
            model=MODEL_LABELS.get(coordinator.machine_type, "FTMS Fitness Machine"),
            name=coordinator.entry.title or coordinator.address,
        )
