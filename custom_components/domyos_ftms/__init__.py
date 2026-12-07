"""The Domyos FTMS integration."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
import homeassistant.helpers.config_validation as cv

from .const import DOMAIN, PLATFORMS
from .coordinator import DomyosFTMSCoordinator
from .workout import DomyosWorkoutEngine, async_register_ws


def _register_services(hass: HomeAssistant, engine: DomyosWorkoutEngine) -> None:
    """Register Domyos workout services once."""
    if hass.data[DOMAIN].get("services_registered"):
        return

    async def _handle_start(call: ServiceCall) -> None:
        await engine.async_start_workout(
            workout_id=call.data["workout_id"],
            intensity_pct=call.data.get("intensity_pct", 100),
            simulate=call.data.get("simulate"),
            entry_id=call.data.get("entry_id"),
        )

    async def _handle_pause(call: ServiceCall) -> None:
        await engine.async_pause_workout()

    async def _handle_resume(call: ServiceCall) -> None:
        await engine.async_resume_workout()

    async def _handle_stop(call: ServiceCall) -> None:
        await engine.async_stop_workout(completed=False)

    async def _handle_skip(call: ServiceCall) -> None:
        await engine.async_skip_segment()

    async def _handle_prev(call: ServiceCall) -> None:
        await engine.async_prev_segment()

    async def _handle_intensity(call: ServiceCall) -> None:
        await engine.async_set_intensity(int(call.data["intensity_pct"]))

    async def _handle_save(call: ServiceCall) -> None:
        await engine.async_save_workout(dict(call.data["workout"]))

    async def _handle_delete(call: ServiceCall) -> None:
        await engine.async_delete_workout(str(call.data["workout_id"]))

    hass.services.async_register(
        DOMAIN,
        "start_workout",
        _handle_start,
        schema=vol.Schema(
            {
                vol.Required("workout_id"): cv.string,
                vol.Optional("intensity_pct", default=100): vol.All(
                    vol.Coerce(int), vol.Range(min=50, max=150)
                ),
                vol.Optional("simulate"): cv.boolean,
                vol.Optional("entry_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(DOMAIN, "pause_workout", _handle_pause)
    hass.services.async_register(DOMAIN, "resume_workout", _handle_resume)
    hass.services.async_register(DOMAIN, "stop_workout", _handle_stop)
    hass.services.async_register(DOMAIN, "skip_segment", _handle_skip)
    hass.services.async_register(DOMAIN, "prev_segment", _handle_prev)
    hass.services.async_register(
        DOMAIN,
        "set_intensity",
        _handle_intensity,
        schema=vol.Schema(
            {
                vol.Required("intensity_pct"): vol.All(
                    vol.Coerce(int), vol.Range(min=50, max=150)
                )
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "save_workout",
        _handle_save,
        schema=vol.Schema({vol.Required("workout"): dict}),
    )
    hass.services.async_register(
        DOMAIN,
        "delete_workout",
        _handle_delete,
        schema=vol.Schema({vol.Required("workout_id"): cv.string}),
    )
    hass.data[DOMAIN]["services_registered"] = True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Domyos FTMS from a config entry."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    engine: DomyosWorkoutEngine | None = domain_data.get("workout_engine")
    if engine is None:
        engine = DomyosWorkoutEngine(hass)
        domain_data["workout_engine"] = engine
        await engine.async_load()
    _register_services(hass, engine)
    async_register_ws(hass, engine)

    coordinator = DomyosFTMSCoordinator(hass, entry)
    domain_data[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_start()
    engine._notify()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    domain_data = hass.data.get(DOMAIN, {})
    coordinator: DomyosFTMSCoordinator | None = domain_data.pop(entry.entry_id, None)
    if coordinator is not None:
        await coordinator.async_stop()
    if domain_data.get("workout_sensor_added") == entry.entry_id:
        domain_data.pop("workout_sensor_added", None)
    return unload_ok
