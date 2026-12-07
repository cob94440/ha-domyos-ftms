"""Sensor platform for Domyos FTMS."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfEnergy,
    UnitOfLength,
    UnitOfPower,
    UnitOfSpeed,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MACHINE_INDOOR_BIKE, MACHINE_ROWER, MACHINE_TREADMILL
from .coordinator import DomyosFTMSCoordinator
from .entity import DomyosFTMSEntity


@dataclass(frozen=True, kw_only=True)
class DomyosSensorDescription(SensorEntityDescription):
    """Describe a Domyos FTMS sensor."""

    machines: tuple[str, ...] = (
        MACHINE_INDOOR_BIKE,
        MACHINE_TREADMILL,
        MACHINE_ROWER,
    )


SENSOR_DESCRIPTIONS: tuple[DomyosSensorDescription, ...] = (
    DomyosSensorDescription(
        key="speed",
        name="Vitesse",
        icon="mdi:speedometer",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    ),
    DomyosSensorDescription(
        key="average_speed",
        name="Vitesse moyenne",
        icon="mdi:speedometer-medium",
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        machines=(MACHINE_INDOOR_BIKE, MACHINE_TREADMILL),
    ),
    DomyosSensorDescription(
        key="cadence",
        name="Cadence",
        icon="mdi:rotate-right",
        native_unit_of_measurement="rpm",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        machines=(MACHINE_INDOOR_BIKE, MACHINE_ROWER),
    ),
    DomyosSensorDescription(
        key="power",
        name="Puissance",
        icon="mdi:flash",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    DomyosSensorDescription(
        key="average_power",
        name="Puissance moyenne",
        icon="mdi:flash-outline",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        machines=(MACHINE_INDOOR_BIKE, MACHINE_ROWER),
    ),
    DomyosSensorDescription(
        key="distance",
        name="Distance",
        icon="mdi:map-marker-distance",
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
    ),
    DomyosSensorDescription(
        key="calories",
        name="Calories",
        icon="mdi:fire",
        native_unit_of_measurement=UnitOfEnergy.KILO_CALORIE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    DomyosSensorDescription(
        key="elapsed_time",
        name="Durée",
        icon="mdi:timer-outline",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    DomyosSensorDescription(
        key="heart_rate",
        name="Fréquence cardiaque",
        icon="mdi:heart-pulse",
        native_unit_of_measurement="bpm",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
    ),
    DomyosSensorDescription(
        key="resistance",
        name="Résistance",
        icon="mdi:gauge",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        machines=(MACHINE_INDOOR_BIKE, MACHINE_ROWER),
    ),
    DomyosSensorDescription(
        key="inclination",
        name="Inclinaison",
        icon="mdi:angle-acute",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        machines=(MACHINE_TREADMILL,),
    ),
    DomyosSensorDescription(
        key="stroke_count",
        name="Coups de rame",
        icon="mdi:rowing",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        machines=(MACHINE_ROWER,),
    ),
    DomyosSensorDescription(
        key="pace_500m",
        name="Allure 500m",
        icon="mdi:timer-sand",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        machines=(MACHINE_ROWER,),
    ),
    DomyosSensorDescription(
        key="rssi",
        name="Signal BLE",
        icon="mdi:bluetooth",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Domyos FTMS sensors."""
    domain_data = hass.data[DOMAIN]
    coordinator: DomyosFTMSCoordinator = domain_data[entry.entry_id]
    entities: list[SensorEntity] = [
        DomyosFTMSSensor(coordinator, desc)
        for desc in SENSOR_DESCRIPTIONS
        if coordinator.machine_type in desc.machines
    ]
    if not domain_data.get("workout_sensor_added") and "workout_engine" in domain_data:
        domain_data["workout_sensor_added"] = entry.entry_id
        entities.append(DomyosWorkoutSessionSensor(domain_data["workout_engine"]))
    async_add_entities(entities)


class DomyosWorkoutSessionSensor(SensorEntity):
    """Global workout session sensor for Domyos FTMS guided workouts & routes."""

    _attr_has_entity_name = False
    _attr_name = "Domyos Workout Session"
    _attr_unique_id = "domyos_ftms_workout_session"
    _attr_icon = "mdi:run-fast"

    def __init__(self, engine) -> None:
        self._engine = engine
        self._unsub = None

    async def async_added_to_hass(self) -> None:
        self._unsub = self._engine.add_listener(self._handle_update)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None

    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        return self._engine.status

    @property
    def extra_state_attributes(self):
        return self._engine.get_state_attributes()


class DomyosFTMSSensor(DomyosFTMSEntity, SensorEntity):
    """A telemetry sensor for a Domyos FTMS machine."""

    entity_description: DomyosSensorDescription

    def __init__(
        self,
        coordinator: DomyosFTMSCoordinator,
        description: DomyosSensorDescription,
    ) -> None:
        """Initialize sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        if description.key == "cadence" and coordinator.machine_type == MACHINE_ROWER:
            self._attr_native_unit_of_measurement = "spm"

    @property
    def native_value(self):
        """Return current sensor value."""
        return self.coordinator.data.get(self.entity_description.key)
