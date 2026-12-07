"""Server-side Workout & Virtual Route Engine for Domyos FTMS.

Replaces Domyos E-Connected (structured time-based interval workouts)
and Kinomap (distance-based elevation routes with YouTube POV playback).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .catalog import BUILTIN_WORKOUTS
from .const import DOMAIN, MACHINE_INDOOR_BIKE, MACHINE_ROWER, MACHINE_TREADMILL

_LOGGER = logging.getLogger(__name__)

STORAGE_KEY = f"{DOMAIN}.workouts"
STORAGE_VERSION = 1


class DomyosWorkoutEngine:
    """Manages structured workouts & distance routes across all Domyos FTMS coordinators."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store = Store[dict[str, Any]](hass, STORAGE_VERSION, STORAGE_KEY)
        self.custom_workouts: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self.catalog_version: int = 1

        # Active session state
        self.status: str = "idle"  # idle | running | paused | completed
        self.active_workout: dict[str, Any] | None = None
        self.active_entry_id: str | None = None
        self.active_machine_type: str | None = None
        self.simulate: bool = False
        self.intensity_pct: int = 100

        self.segment_index: int = 0
        self.segment_elapsed_s: float = 0.0
        self.total_elapsed_s: float = 0.0
        self.session_distance_km: float = 0.0
        self._start_machine_distance_km: float | None = None
        self.session_calories: float = 0.0
        self._start_machine_calories: float | None = None
        self.last_summary: dict[str, Any] | None = None

        self._ticker_task: asyncio.Task | None = None
        self._listeners: list[Any] = []
        self._loaded: bool = False

    async def async_load(self) -> None:
        """Load custom workouts and history from HA storage."""
        if self._loaded:
            return
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self.custom_workouts = list(stored.get("custom_workouts", []))
            self.history = list(stored.get("history", []))
        self._loaded = True
        self.catalog_version += 1
        self._notify()

    async def _async_save_storage(self) -> None:
        await self._store.async_save(
            {
                "custom_workouts": self.custom_workouts,
                "history": self.history[:30],
            }
        )
        self.catalog_version += 1

    def add_listener(self, listener: Any) -> Any:
        self._listeners.append(listener)

        def _remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _remove

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                _LOGGER.debug("Workout listener error", exc_info=True)

    def get_coordinators(self) -> dict[str, Any]:
        """Return all active DomyosFTMSCoordinator instances keyed by entry_id."""
        raw = self.hass.data.get(DOMAIN, {})
        return {
            k: v
            for k, v in raw.items()
            if k
            not in (
                "workout_engine",
                "services_registered",
                "ws_registered",
                "workout_sensor_added",
            )
        }

    def find_coordinator(
        self, machine_type: str | None = None, entry_id: str | None = None
    ) -> Any | None:
        coords = self.get_coordinators()
        if entry_id and entry_id in coords:
            return coords[entry_id]
        if machine_type:
            for coord in coords.values():
                if coord.machine_type == machine_type:
                    return coord
        return None

    def all_workouts(self) -> list[dict[str, Any]]:
        return BUILTIN_WORKOUTS + self.custom_workouts

    def get_workout(self, workout_id: str) -> dict[str, Any] | None:
        for w in self.all_workouts():
            if w["id"] == workout_id:
                return w
        return None

    def get_machines(self) -> list[dict[str, Any]]:
        return [
            {
                "entry_id": eid,
                "name": c.entry.title,
                "machine_type": c.machine_type,
                "connected": c.is_connected,
                "workout_active": bool(c.data.get("workout_active")),
            }
            for eid, c in self.get_coordinators().items()
        ]

    def get_catalog_payload(self) -> dict[str, Any]:
        return {
            "catalog_version": self.catalog_version,
            "machines": self.get_machines(),
            "workouts": self.all_workouts(),
            "history": self.history[:20],
        }

    async def async_start_workout(
        self,
        workout_id: str,
        intensity_pct: int = 100,
        simulate: bool | None = None,
        entry_id: str | None = None,
    ) -> None:
        """Start a workout (time or distance mode)."""
        await self.async_load()
        workout = self.get_workout(workout_id)
        if workout is None:
            _LOGGER.warning("Domyos workout not found: %s", workout_id)
            return

        if self._ticker_task and not self._ticker_task.done():
            self._ticker_task.cancel()

        mtype = workout["machine_type"]
        coord = self.find_coordinator(machine_type=mtype, entry_id=entry_id)

        if simulate is None:
            use_sim = not (coord and coord.is_connected)
        else:
            use_sim = bool(simulate)

        self.active_workout = workout
        self.active_machine_type = mtype
        self.active_entry_id = coord.entry.entry_id if coord else None
        self.simulate = use_sim
        self.intensity_pct = max(50, min(150, int(intensity_pct)))

        self.status = "running"
        self.segment_index = 0
        self.segment_elapsed_s = 0.0
        self.total_elapsed_s = 0.0
        self.session_distance_km = 0.0
        self.session_calories = 0.0
        self.last_summary = None

        if coord and coord.is_connected and not use_sim:
            self._start_machine_distance_km = float(coord.data.get("distance") or 0.0)
            self._start_machine_calories = float(coord.data.get("calories") or 0.0)
            try:
                await coord.async_start_resume()
            except Exception as err:
                _LOGGER.warning("Failed to start FTMS machine: %s", err)
        else:
            self._start_machine_distance_km = 0.0
            self._start_machine_calories = 0.0

        await self._apply_current_segment()
        self._notify()
        self._ticker_task = self.hass.async_create_task(self._run_loop())

    async def async_pause_workout(self) -> None:
        if self.status != "running":
            return
        self.status = "paused"
        coord = self.find_coordinator(self.active_machine_type, self.active_entry_id)
        if coord and coord.is_connected and not self.simulate:
            try:
                await coord.async_pause()
            except Exception as err:
                _LOGGER.warning("Failed to pause FTMS machine: %s", err)
        self._notify()

    async def async_resume_workout(self) -> None:
        if self.status != "paused" or not self.active_workout:
            return
        self.status = "running"
        coord = self.find_coordinator(self.active_machine_type, self.active_entry_id)
        if coord and coord.is_connected and not self.simulate:
            try:
                await coord.async_start_resume()
            except Exception as err:
                _LOGGER.warning("Failed to resume FTMS machine: %s", err)
            await self._apply_current_segment()
        self._notify()

    async def async_stop_workout(self, completed: bool = False) -> None:
        if self._ticker_task and not self._ticker_task.done():
            self._ticker_task.cancel()
        self._ticker_task = None

        coord = self.find_coordinator(self.active_machine_type, self.active_entry_id)
        if coord and coord.is_connected and not self.simulate:
            try:
                if coord.machine_type == MACHINE_TREADMILL:
                    await coord.async_set_target_inclination(0.0)
                await coord.async_stop_workout()
            except Exception as err:
                _LOGGER.warning("Failed to stop FTMS machine: %s", err)

        if self.active_workout and self.total_elapsed_s >= 10:
            summary = {
                "date": datetime.now(timezone.utc).isoformat(),
                "workout_id": self.active_workout["id"],
                "name": self.active_workout["name"],
                "machine_type": self.active_machine_type,
                "mode": self.active_workout.get("mode", "time"),
                "duration_s": round(self.total_elapsed_s),
                "distance_km": round(self.session_distance_km, 2),
                "calories": round(self.session_calories),
                "intensity_pct": self.intensity_pct,
                "completed": completed,
                "simulate": self.simulate,
            }
            self.last_summary = summary
            self.history.insert(0, summary)
            self.history = self.history[:30]
            await self._async_save_storage()

        self.status = "completed" if completed else "idle"
        if not completed:
            self.active_workout = None
        self._notify()

    async def async_skip_segment(self) -> None:
        if self.status not in ("running", "paused") or not self.active_workout:
            return
        segs = self.active_workout["segments"]
        if self.segment_index + 1 >= len(segs):
            await self.async_stop_workout(completed=True)
            return
        if self.active_workout.get("mode") == "distance" and self.simulate:
            self.session_distance_km = sum(
                float(s.get("distance_km", 0.5)) for s in segs[: self.segment_index + 1]
            )
        self.segment_index += 1
        self.segment_elapsed_s = 0.0
        await self._apply_current_segment()
        self._notify()

    async def async_prev_segment(self) -> None:
        if self.status not in ("running", "paused") or not self.active_workout:
            return
        segs = self.active_workout["segments"]
        self.segment_index = max(0, self.segment_index - 1)
        self.segment_elapsed_s = 0.0
        if self.active_workout.get("mode") == "distance" and self.simulate:
            self.session_distance_km = sum(
                float(s.get("distance_km", 0.5)) for s in segs[: self.segment_index]
            )
        await self._apply_current_segment()
        self._notify()

    async def async_set_intensity(self, intensity_pct: int) -> None:
        self.intensity_pct = max(50, min(150, int(intensity_pct)))
        if self.status == "running" and self.active_workout:
            await self._apply_current_segment()
        self._notify()

    async def async_save_workout(self, workout: dict[str, Any]) -> None:
        await self.async_load()
        wid = str(workout.get("id") or f"custom_{int(datetime.now().timestamp())}")
        clean = {
            "id": wid,
            "name": str(workout.get("name", "Séance perso")),
            "machine_type": str(workout.get("machine_type", MACHINE_TREADMILL)),
            "mode": "distance" if workout.get("mode") == "distance" else "time",
            "category": str(workout.get("category", "Perso")),
            "difficulty": str(workout.get("difficulty", "Intermédiaire")),
            "description": str(workout.get("description", "")),
            "youtube_id": str(workout.get("youtube_id", "")),
            "builtin": False,
            "segments": list(workout.get("segments", [])),
        }
        self.custom_workouts = [w for w in self.custom_workouts if w["id"] != wid]
        self.custom_workouts.append(clean)
        await self._async_save_storage()
        self._notify()

    async def async_delete_workout(self, workout_id: str) -> None:
        await self.async_load()
        self.custom_workouts = [
            w for w in self.custom_workouts if w["id"] != workout_id
        ]
        await self._async_save_storage()
        self._notify()

    def _scaled_targets(self, seg: dict[str, Any]) -> dict[str, float]:
        factor = self.intensity_pct / 100.0
        out: dict[str, float] = {}
        if "speed" in seg and seg["speed"] is not None:
            out["speed"] = round(max(1.0, min(18.0, float(seg["speed"]) * factor)), 1)
        if "incline" in seg and seg["incline"] is not None:
            out["incline"] = round(
                max(0.0, min(12.0, float(seg["incline"]) * factor * 2.0)) / 2.0, 1
            )
        if "power" in seg and seg["power"] is not None:
            out["power"] = (
                round(max(20.0, min(400.0, float(seg["power"]) * factor)) / 5.0) * 5.0
            )
        if "resistance" in seg and seg["resistance"] is not None:
            out["resistance"] = float(
                max(1, min(15, round(float(seg["resistance"]) * factor)))
            )
        return out

    async def _apply_current_segment(self) -> None:
        if not self.active_workout:
            return
        segs = self.active_workout["segments"]
        if not (0 <= self.segment_index < len(segs)):
            return
        targets = self._scaled_targets(segs[self.segment_index])
        coord = self.find_coordinator(self.active_machine_type, self.active_entry_id)
        if not coord or not coord.is_connected or self.simulate:
            return
        try:
            if "speed" in targets:
                await coord.async_set_target_speed(targets["speed"])
            if "incline" in targets:
                await coord.async_set_target_inclination(targets["incline"])
            if "power" in targets:
                await coord.async_set_target_power(targets["power"])
            if "resistance" in targets:
                await coord.async_set_target_resistance(targets["resistance"])
        except Exception as err:
            _LOGGER.warning("Error applying FTMS targets %s: %s", targets, err)

    async def _run_loop(self) -> None:
        """1 Hz workout ticker."""
        try:
            while self.active_workout and self.status in ("running", "paused"):
                await asyncio.sleep(1.0)
                if self.status != "running" or not self.active_workout:
                    continue

                segs = self.active_workout["segments"]
                if self.segment_index >= len(segs):
                    await self.async_stop_workout(completed=True)
                    return

                cur = segs[self.segment_index]
                targets = self._scaled_targets(cur)
                mode = self.active_workout.get("mode", "time")
                coord = self.find_coordinator(
                    self.active_machine_type, self.active_entry_id
                )

                self.total_elapsed_s += 1.0
                self.segment_elapsed_s += 1.0

                if coord and coord.is_connected and not self.simulate:
                    raw_dist = float(coord.data.get("distance") or 0.0)
                    raw_cal = float(coord.data.get("calories") or 0.0)
                    if self._start_machine_distance_km is None:
                        self._start_machine_distance_km = raw_dist
                    if self._start_machine_calories is None:
                        self._start_machine_calories = raw_cal
                    self.session_distance_km = max(
                        self.session_distance_km,
                        max(0.0, raw_dist - self._start_machine_distance_km),
                    )
                    self.session_calories = max(
                        self.session_calories,
                        max(0.0, raw_cal - self._start_machine_calories),
                    )
                else:
                    if self.active_machine_type == MACHINE_TREADMILL:
                        sim_kmh = targets.get("speed", 7.0)
                    elif self.active_machine_type == MACHINE_INDOOR_BIKE:
                        sim_kmh = 24.0 + (targets.get("power", 140) - 120) * 0.05
                    else:
                        sim_kmh = 11.5
                    self.session_distance_km += max(1.0, sim_kmh) / 3600.0
                    self.session_calories += 0.16 * (self.intensity_pct / 100.0)

                advance = False
                if mode == "time":
                    if self.segment_elapsed_s >= float(cur.get("duration_s", 60)):
                        advance = True
                else:
                    cum_km = sum(
                        float(s.get("distance_km", 0.5))
                        for s in segs[: self.segment_index + 1]
                    )
                    if self.session_distance_km >= cum_km:
                        advance = True

                if advance:
                    if self.segment_index + 1 >= len(segs):
                        await self.async_stop_workout(completed=True)
                        return
                    self.segment_index += 1
                    self.segment_elapsed_s = 0.0
                    await self._apply_current_segment()

                self._notify()
        except asyncio.CancelledError:
            return

    def get_state_attributes(self) -> dict[str, Any]:
        """Lightweight attribute snapshot (< 2 KB) for sensor.domyos_workout_session."""
        cur_seg = None
        next_seg = None
        cur_targets: dict[str, float] = {}
        next_targets: dict[str, float] = {}
        seg_remaining = 0.0
        total_target = 0.0
        total_progress_pct = 0.0
        countdown_warning = False

        if self.active_workout and self.active_workout.get("segments"):
            segs = self.active_workout["segments"]
            mode = self.active_workout.get("mode", "time")
            idx = min(self.segment_index, len(segs) - 1)
            cur_seg = segs[idx]
            cur_targets = self._scaled_targets(cur_seg)
            if idx + 1 < len(segs):
                next_seg = segs[idx + 1]
                next_targets = self._scaled_targets(next_seg)

            if mode == "time":
                seg_dur = float(cur_seg.get("duration_s", 60))
                seg_remaining = max(0.0, seg_dur - self.segment_elapsed_s)
                total_target = sum(float(s.get("duration_s", 60)) for s in segs)
                total_progress_pct = (
                    min(100.0, round(self.total_elapsed_s / total_target * 100.0, 1))
                    if total_target > 0
                    else 0.0
                )
                countdown_warning = (
                    self.status == "running"
                    and next_seg is not None
                    and seg_remaining <= 10
                )
            else:
                cum_end = sum(float(s.get("distance_km", 0.5)) for s in segs[: idx + 1])
                seg_remaining = max(0.0, round(cum_end - self.session_distance_km, 2))
                total_target = round(
                    sum(float(s.get("distance_km", 0.5)) for s in segs), 2
                )
                total_progress_pct = (
                    min(
                        100.0,
                        round(self.session_distance_km / total_target * 100.0, 1),
                    )
                    if total_target > 0
                    else 0.0
                )
                countdown_warning = (
                    self.status == "running"
                    and next_seg is not None
                    and seg_remaining <= 0.08
                )

        coord = self.find_coordinator(self.active_machine_type, self.active_entry_id)
        if coord and coord.is_connected and not self.simulate:
            telemetry = {
                "speed": coord.data.get("speed", 0.0),
                "inclination": coord.data.get("inclination", 0.0),
                "resistance": coord.data.get("resistance", 0),
                "power": coord.data.get("power", 0),
                "cadence": coord.data.get("cadence", 0.0),
                "heart_rate": coord.data.get("heart_rate"),
                "pace_500m": coord.data.get("pace_500m", 0),
            }
        else:
            telemetry = {
                "speed": cur_targets.get("speed", 0.0) if self.status == "running" else 0.0,
                "inclination": cur_targets.get("incline", 0.0),
                "resistance": cur_targets.get("resistance", 0),
                "power": cur_targets.get("power", 0) if self.status == "running" else 0,
                "cadence": (
                    85
                    if self.active_machine_type == MACHINE_INDOOR_BIKE
                    and self.status == "running"
                    else (
                        24
                        if self.active_machine_type == MACHINE_ROWER
                        and self.status == "running"
                        else 0
                    )
                ),
                "heart_rate": None,
                "pace_500m": (
                    135
                    if self.active_machine_type == MACHINE_ROWER
                    and self.status == "running"
                    else 0
                ),
            }

        return {
            "catalog_version": self.catalog_version,
            "workout_count": len(self.all_workouts()),
            "active_workout": self.active_workout,
            "machine_type": self.active_machine_type,
            "simulate": self.simulate,
            "intensity_pct": self.intensity_pct,
            "segment_index": self.segment_index,
            "segment_name": cur_seg["name"] if cur_seg else None,
            "segment_targets": cur_targets,
            "segment_remaining": round(seg_remaining, 2),
            "next_segment_name": next_seg["name"] if next_seg else None,
            "next_segment_targets": next_targets,
            "countdown_warning": countdown_warning,
            "total_elapsed_s": round(self.total_elapsed_s),
            "total_target": total_target,
            "total_progress_pct": total_progress_pct,
            "distance_km": round(self.session_distance_km, 2),
            "calories": round(self.session_calories),
            "telemetry": telemetry,
            "last_summary": self.last_summary,
            "machines": self.get_machines(),
        }


def async_register_ws(hass: HomeAssistant, engine: DomyosWorkoutEngine) -> None:
    """Register WebSocket API for fetching the full 60+ workout catalog & history."""
    if hass.data[DOMAIN].get("ws_registered"):
        return

    @websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_catalog"})
    @websocket_api.async_response
    async def ws_get_catalog(
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
    ) -> None:
        await engine.async_load()
        connection.send_result(msg["id"], engine.get_catalog_payload())

    websocket_api.async_register_command(hass, ws_get_catalog)
    hass.data[DOMAIN]["ws_registered"] = True
