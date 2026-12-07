"""Number platform (FTMS Control Point targets) for Domyos FTMS."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfPower, UnitOfSpeed
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MACHINE_INDOOR_BIKE, MACHINE_ROWER, MACHINE_TREADMILL
from .coordinator import DomyosFTMSCoordinator
from .entity import DomyosFTMSEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up FTMS target number entities per machine type."""
    coordinator: DomyosFTMSCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[NumberEntity] = []

    if coordinator.machine_type == MACHINE_TREADMILL:
        entities.extend(
            [
                DomyosTargetSpeedNumber(coordinator),
                DomyosTargetInclinationNumber(coordinator),
            ]
        )
    elif coordinator.machine_type == MACHINE_INDOOR_BIKE:
        entities.extend(
            [
                DomyosTargetResistanceNumber(coordinator),
                DomyosTargetPowerNumber(coordinator),
            ]
        )
    elif coordinator.machine_type == MACHINE_ROWER:
        entities.append(DomyosTargetResistanceNumber(coordinator))

    async_add_entities(entities)


class DomyosTargetSpeedNumber(DomyosFTMSEntity, NumberEntity):
    """Target speed for Treadmill (T900D)."""

    _attr_name = "Vitesse cible"
    _attr_icon = "mdi:speedometer"
    _attr_native_unit_of_measurement = UnitOfSpeed.KILOMETERS_PER_HOUR
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "target_speed")

    @property
    def available(self) -> bool:
        return self.coordinator.is_connected

    @property
    def native_min_value(self) -> float:
        return self.coordinator.speed_range[0]

    @property
    def native_max_value(self) -> float:
        return self.coordinator.speed_range[1]

    @property
    def native_step(self) -> float:
        return self.coordinator.speed_range[2]

    @property
    def native_value(self) -> float:
        return self.coordinator.target_speed

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_target_speed(value)


class DomyosTargetInclinationNumber(DomyosFTMSEntity, NumberEntity):
    """Target inclination for Treadmill (T900D)."""

    _attr_name = "Inclinaison cible"
    _attr_icon = "mdi:angle-acute"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "target_inclination")

    @property
    def available(self) -> bool:
        return self.coordinator.is_connected

    @property
    def native_min_value(self) -> float:
        return self.coordinator.incline_range[0]

    @property
    def native_max_value(self) -> float:
        return self.coordinator.incline_range[1]

    @property
    def native_step(self) -> float:
        return self.coordinator.incline_range[2]

    @property
    def native_value(self) -> float:
        return self.coordinator.target_inclination

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_target_inclination(value)


class DomyosTargetResistanceNumber(DomyosFTMSEntity, NumberEntity):
    """Target resistance level for Bike (EB900B) and Rower (500B)."""

    _attr_name = "Résistance cible"
    _attr_icon = "mdi:gauge"
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "target_resistance")

    @property
    def available(self) -> bool:
        return self.coordinator.is_connected

    @property
    def native_min_value(self) -> float:
        return self.coordinator.resistance_range[0]

    @property
    def native_max_value(self) -> float:
        return self.coordinator.resistance_range[1]

    @property
    def native_step(self) -> float:
        return self.coordinator.resistance_range[2]

    @property
    def native_value(self) -> float:
        return self.coordinator.target_resistance

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_target_resistance(value)


class DomyosTargetPowerNumber(DomyosFTMSEntity, NumberEntity):
    """Target power (ERG mode) for Indoor Bike (EB900B)."""

    _attr_name = "Puissance cible"
    _attr_icon = "mdi:flash"
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "target_power")

    @property
    def available(self) -> bool:
        return self.coordinator.is_connected

    @property
    def native_min_value(self) -> float:
        return self.coordinator.power_range[0]

    @property
    def native_max_value(self) -> float:
        return self.coordinator.power_range[1]

    @property
    def native_step(self) -> float:
        return self.coordinator.power_range[2]

    @property
    def native_value(self) -> float:
        return self.coordinator.target_power

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_target_power(value)
