"""Button platform (Start / Pause / Stop) for Domyos FTMS."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DomyosFTMSCoordinator
from .entity import DomyosFTMSEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Domyos FTMS control buttons."""
    coordinator: DomyosFTMSCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            DomyosStartButton(coordinator),
            DomyosPauseButton(coordinator),
            DomyosStopButton(coordinator),
        ]
    )


class DomyosStartButton(DomyosFTMSEntity, ButtonEntity):
    """Start or resume workout."""

    _attr_name = "Démarrer / Reprendre"
    _attr_icon = "mdi:play"

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "start_resume")

    @property
    def available(self) -> bool:
        return self.coordinator.is_connected

    async def async_press(self) -> None:
        await self.coordinator.async_start_resume()


class DomyosPauseButton(DomyosFTMSEntity, ButtonEntity):
    """Pause workout."""

    _attr_name = "Pause"
    _attr_icon = "mdi:pause"

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "pause")

    @property
    def available(self) -> bool:
        return self.coordinator.is_connected

    async def async_press(self) -> None:
        await self.coordinator.async_pause()


class DomyosStopButton(DomyosFTMSEntity, ButtonEntity):
    """Stop workout."""

    _attr_name = "Arrêter"
    _attr_icon = "mdi:stop"

    def __init__(self, coordinator: DomyosFTMSCoordinator) -> None:
        super().__init__(coordinator, "stop")

    @property
    def available(self) -> bool:
        return self.coordinator.is_connected

    async def async_press(self) -> None:
        await self.coordinator.async_stop_workout()
