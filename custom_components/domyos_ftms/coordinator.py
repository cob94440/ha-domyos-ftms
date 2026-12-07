"""BLE FTMS coordinator for Domyos fitness equipment."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import struct
import time
from typing import Any

from bleak import BleakClient
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CHAR_CONTROL_POINT,
    CHAR_INCLINE_RANGE,
    CHAR_MACHINE_STATUS,
    CHAR_POWER_RANGE,
    CHAR_RESISTANCE_RANGE,
    CHAR_SPEED_RANGE,
    CONF_ADDRESS,
    CONF_MACHINE_TYPE,
    DOMAIN,
    MACHINE_DATA_CHAR,
    OP_REQUEST_CONTROL,
    OP_SET_TARGET_INCLINATION,
    OP_SET_TARGET_POWER,
    OP_SET_TARGET_RESISTANCE,
    OP_SET_TARGET_SPEED,
    OP_START_RESUME,
    OP_STOP_PAUSE,
    STOP_PARAM_PAUSE,
    STOP_PARAM_STOP,
)
from .ftms_parser import parse_ftms_payload

_LOGGER = logging.getLogger(__name__)


def _default_state() -> dict[str, Any]:
    """Return idle/reset telemetry dict."""
    return {
        "connected": False,
        "workout_active": False,
        "speed": 0.0,
        "average_speed": 0.0,
        "cadence": 0.0,
        "power": 0,
        "average_power": 0,
        "distance": 0.0,
        "calories": 0,
        "elapsed_time": 0,
        "heart_rate": None,
        "resistance": 0,
        "inclination": 0.0,
        "elevation_gain": 0.0,
        "stroke_count": 0,
        "pace_500m": 0,
        "rssi": None,
    }


class DomyosFTMSCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Manage automatic BLE connection, telemetry push and FTMS Control Point."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.data[CONF_ADDRESS]}",
        )
        self.entry = entry
        self.address: str = entry.data[CONF_ADDRESS].upper()
        self.machine_type: str = entry.data[CONF_MACHINE_TYPE]
        self.data = _default_state()

        self.ble_paused: bool = False
        self._client: BleakClient | None = None
        self._connect_lock = asyncio.Lock()
        self._cmd_lock = asyncio.Lock()
        self._has_control: bool = False
        self._cancel_bt_callback: Any = None
        self._cancel_retry_timer: Any = None
        self._connect_task: asyncio.Task | None = None
        self._last_fail_ts: float = 0.0
        self._needs_pair: bool = False
        self._stopped: bool = False

        # Supported target ranges (updated from BLE characteristics on connect)
        self.speed_range: tuple[float, float, float] = (1.0, 18.0, 0.1)
        self.incline_range: tuple[float, float, float] = (0.0, 10.0, 0.5)
        self.resistance_range: tuple[float, float, float] = (1.0, 15.0, 1.0)
        self.power_range: tuple[float, float, float] = (20.0, 400.0, 5.0)

        # Last commanded targets
        self.target_speed: float = 1.0
        self.target_inclination: float = 0.0
        self.target_resistance: float = 1.0
        self.target_power: float = 100.0

    async def async_start(self) -> None:
        """Register BLE advertisement callback for auto-connect."""
        self._stopped = False
        self._cancel_bt_callback = bluetooth.async_register_callback(
            self.hass,
            self._async_handle_bluetooth_event,
            bluetooth.BluetoothCallbackMatcher(address=self.address),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        self._cancel_retry_timer = async_track_time_interval(
            self.hass,
            self._async_periodic_check,
            timedelta(seconds=30),
        )
        # If the machine is already advertising right now, connect immediately
        if not self.ble_paused and bluetooth.async_address_present(
            self.hass, self.address, connectable=True
        ):
            self._schedule_connect()

    async def async_stop(self) -> None:
        """Stop callbacks and disconnect."""
        self._stopped = True
        if self._cancel_bt_callback:
            self._cancel_bt_callback()
            self._cancel_bt_callback = None
        if self._cancel_retry_timer:
            self._cancel_retry_timer()
            self._cancel_retry_timer = None
        if self._connect_task and not self._connect_task.done():
            self._connect_task.cancel()
        await self._async_disconnect()

    @callback
    def _async_periodic_check(self, _now: Any) -> None:
        """Refresh RSSI and retry connection every 30s if machine is advertising."""
        if self._stopped or self.ble_paused or self.is_connected:
            return
        service_info = bluetooth.async_last_service_info(
            self.hass, self.address, connectable=True
        )
        if service_info is None:
            return
        if self.data.get("rssi") != service_info.rssi:
            self.data["rssi"] = service_info.rssi
            self.async_set_updated_data(dict(self.data))
        self._schedule_connect()

    async def async_set_ble_paused(self, paused: bool) -> None:
        """Pause or resume BLE auto-connection (frees BLE for Kinomap/Zwift)."""
        self.ble_paused = paused
        if paused:
            await self._async_disconnect()
        elif bluetooth.async_address_present(
            self.hass, self.address, connectable=True
        ):
            self._schedule_connect()
        self.async_set_updated_data(dict(self.data))

    @callback
    def _async_handle_bluetooth_event(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Handle BLE advertisements from this machine."""
        if self.data.get("rssi") != service_info.rssi:
            self.data["rssi"] = service_info.rssi
            self.async_set_updated_data(dict(self.data))

        if (
            not self._stopped
            and not self.ble_paused
            and not self.is_connected
            and service_info.connectable
        ):
            self._schedule_connect()

    @property
    def is_connected(self) -> bool:
        """Return True if BLE client is connected."""
        return bool(self._client and self._client.is_connected)

    def _schedule_connect(self) -> None:
        """Schedule a background connection attempt if none is running."""
        if self._connect_task and not self._connect_task.done():
            return
        if time.monotonic() - self._last_fail_ts < 5.0:
            return
        self._connect_task = self.hass.async_create_task(self._async_connect())

    async def _async_connect(self) -> None:
        """Connect to the FTMS machine and subscribe to notifications."""
        async with self._connect_lock:
            if self._stopped or self.ble_paused or self.is_connected:
                return
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            )
            if ble_device is None:
                return
            try:
                _LOGGER.debug(
                    "Connecting to Domyos FTMS %s (%s)",
                    self.address,
                    self.machine_type,
                )
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    ble_device,
                    self.entry.title or self.address,
                    disconnected_callback=self._on_disconnect,
                    max_attempts=4,
                    ble_device_callback=lambda: bluetooth.async_ble_device_from_address(
                        self.hass, self.address, connectable=True
                    ),
                )
                self._client = client
                self._has_control = False
                _LOGGER.debug(
                    "BLE connected to %s (needs_pair=%s), services=%s",
                    self.address,
                    self._needs_pair,
                    [s.uuid for s in client.services],
                )
                if self._needs_pair:
                    try:
                        _LOGGER.debug("Pairing with Domyos FTMS %s", self.address)
                        await client.pair()
                    except (BleakError, NotImplementedError, OSError) as pair_err:
                        _LOGGER.debug(
                            "Pairing attempt on %s returned: %s", self.address, pair_err
                        )

                data_char = MACHINE_DATA_CHAR[self.machine_type]
                _LOGGER.debug("Subscribing to FTMS data char %s on %s", data_char, self.address)
                try:
                    await client.start_notify(data_char, self._on_ftms_data)
                except BleakError as notify_err:
                    err_txt = str(notify_err).lower()
                    if (
                        not self._needs_pair
                        and any(
                            k in err_txt
                            for k in ("authorization", "authentication", "encryption", "(8)", "(5)")
                        )
                    ):
                        _LOGGER.info(
                            "Domyos FTMS %s requires BLE pairing (%s); enabling pairing for retry",
                            self.address,
                            notify_err,
                        )
                        self._needs_pair = True
                        self._last_fail_ts = 0.0
                    raise

                await self._read_supported_ranges(client)

                # Optional notifications: Control Point & Machine Status
                for opt_char, handler in (
                    (CHAR_CONTROL_POINT, self._on_control_point),
                    (CHAR_MACHINE_STATUS, self._on_machine_status),
                ):
                    try:
                        _LOGGER.debug("Subscribing to optional FTMS char %s on %s", opt_char, self.address)
                        await client.start_notify(opt_char, handler)
                    except BleakError as opt_err:
                        _LOGGER.debug(
                            "Optional FTMS char %s not subscribable on %s: %s",
                            opt_char,
                            self.address,
                            opt_err,
                        )

                new_data = dict(self.data)
                new_data["connected"] = True
                self.async_set_updated_data(new_data)
                _LOGGER.info(
                    "Connected to Domyos FTMS %s (%s)", self.entry.title, self.address
                )
            except (BleakError, TimeoutError, OSError) as err:
                self._last_fail_ts = time.monotonic()
                _LOGGER.debug(
                    "BLE connect failed for %s: %s", self.address, err
                )
                await self._async_disconnect()

    async def _read_supported_ranges(self, client: BleakClient) -> None:
        """Read supported speed/incline/resistance/power ranges if exposed."""
        try:
            raw = await client.read_gatt_char(CHAR_SPEED_RANGE)
            if len(raw) >= 6:
                mn, mx, inc = struct.unpack_from("<HHH", raw, 0)
                if mx > mn:
                    self.speed_range = (
                        round(mn * 0.01, 2),
                        round(mx * 0.01, 2),
                        max(0.1, round(inc * 0.01, 2)),
                    )
        except Exception:  # noqa: BLE001
            pass

        try:
            raw = await client.read_gatt_char(CHAR_INCLINE_RANGE)
            if len(raw) >= 6:
                mn, mx, inc = struct.unpack_from("<hhH", raw, 0)
                if mx > mn:
                    self.incline_range = (
                        round(mn * 0.1, 1),
                        round(mx * 0.1, 1),
                        max(0.5, round(inc * 0.1, 1)),
                    )
        except Exception:  # noqa: BLE001
            pass

        try:
            raw = await client.read_gatt_char(CHAR_RESISTANCE_RANGE)
            if len(raw) >= 6:
                mn, mx, inc = struct.unpack_from("<hhH", raw, 0)
                if mx > mn:
                    self.resistance_range = (
                        round(mn * 0.1, 1),
                        round(mx * 0.1, 1),
                        max(0.5, round(inc * 0.1, 1)),
                    )
        except Exception:  # noqa: BLE001
            pass

        try:
            raw = await client.read_gatt_char(CHAR_POWER_RANGE)
            if len(raw) >= 6:
                mn, mx, inc = struct.unpack_from("<hhH", raw, 0)
                if mx > mn:
                    self.power_range = (float(mn), float(mx), max(1.0, float(inc)))
        except Exception:  # noqa: BLE001
            pass

    @callback
    def _on_disconnect(self, _client: BleakClient) -> None:
        """Reset live state cleanly when machine powers off or disconnects."""
        _LOGGER.debug("Domyos FTMS %s disconnected", self.address)
        self._client = None
        self._has_control = False
        rssi = self.data.get("rssi")
        reset = _default_state()
        reset["rssi"] = rssi
        self.async_set_updated_data(reset)

    async def _async_disconnect(self) -> None:
        """Disconnect active BLE client safely."""
        client = self._client
        self._client = None
        self._has_control = False
        if client is not None:
            try:
                if client.is_connected:
                    await client.disconnect()
            except BleakError:
                pass
        rssi = self.data.get("rssi")
        reset = _default_state()
        reset["rssi"] = rssi
        self.async_set_updated_data(reset)

    @callback
    def _on_ftms_data(self, _handle: Any, raw: bytearray) -> None:
        """Handle incoming FTMS data notification."""
        parsed = parse_ftms_payload(self.machine_type, bytes(raw))
        if not parsed:
            return
        new_data = dict(self.data)
        new_data.update(parsed)
        new_data["connected"] = True
        new_data["workout_active"] = bool(
            (new_data.get("speed") or 0) > 0
            or (new_data.get("power") or 0) > 0
            or (new_data.get("cadence") or 0) > 0
        )
        self.async_set_updated_data(new_data)

    @callback
    def _on_control_point(self, _handle: Any, raw: bytearray) -> None:
        """Log FTMS Control Point response (OpCode 0x80)."""
        if len(raw) >= 3 and raw[0] == 0x80:
            req_op, result = raw[1], raw[2]
            _LOGGER.debug(
                "FTMS Control Point response on %s: op=0x%02x result=0x%02x",
                self.address,
                req_op,
                result,
            )

    @callback
    def _on_machine_status(self, _handle: Any, raw: bytearray) -> None:
        """Handle FTMS Machine Status notifications (0x2ADA)."""
        if not raw:
            return
        _LOGGER.debug("FTMS Machine Status on %s: %s", self.address, raw.hex())

    async def _async_send_control(self, payload: bytes) -> bool:
        """Request control if needed and write payload to Control Point (0x2AD9)."""
        async with self._cmd_lock:
            if not self.is_connected or self._client is None:
                _LOGGER.warning(
                    "Cannot send FTMS command to %s: not connected", self.address
                )
                return False
            try:
                if not self._has_control:
                    await self._client.write_gatt_char(
                        CHAR_CONTROL_POINT,
                        bytes([OP_REQUEST_CONTROL]),
                        response=True,
                    )
                    self._has_control = True
                    await asyncio.sleep(0.15)
                await self._client.write_gatt_char(
                    CHAR_CONTROL_POINT, payload, response=True
                )
                return True
            except BleakError as err:
                _LOGGER.warning("FTMS command failed on %s: %s", self.address, err)
                self._has_control = False
                return False

    async def async_start_resume(self) -> None:
        """Send Start/Resume (0x07)."""
        await self._async_send_control(bytes([OP_START_RESUME]))

    async def async_pause(self) -> None:
        """Send Pause (0x08, 0x02)."""
        await self._async_send_control(bytes([OP_STOP_PAUSE, STOP_PARAM_PAUSE]))

    async def async_stop_workout(self) -> None:
        """Send Stop (0x08, 0x01)."""
        await self._async_send_control(bytes([OP_STOP_PAUSE, STOP_PARAM_STOP]))

    async def async_set_target_speed(self, kmh: float) -> None:
        """Set target speed in km/h (FTMS unit: 0.01 km/h uint16)."""
        self.target_speed = kmh
        val = max(0, int(round(kmh * 100)))
        await self._async_send_control(struct.pack("<BH", OP_SET_TARGET_SPEED, val))
        self.async_set_updated_data(dict(self.data))

    async def async_set_target_inclination(self, pct: float) -> None:
        """Set target inclination in % (FTMS unit: 0.1% sint16)."""
        self.target_inclination = pct
        val = int(round(pct * 10))
        await self._async_send_control(
            struct.pack("<Bh", OP_SET_TARGET_INCLINATION, val)
        )
        self.async_set_updated_data(dict(self.data))

    async def async_set_target_resistance(self, level: float) -> None:
        """Set target resistance level (FTMS unit: 0.1 uint8/sint8)."""
        self.target_resistance = level
        val = max(0, min(255, int(round(level * 10))))
        await self._async_send_control(
            struct.pack("<BB", OP_SET_TARGET_RESISTANCE, val)
        )
        self.async_set_updated_data(dict(self.data))

    async def async_set_target_power(self, watts: float) -> None:
        """Set target power in Watts (FTMS unit: 1 W sint16)."""
        self.target_power = watts
        val = int(round(watts))
        await self._async_send_control(struct.pack("<Bh", OP_SET_TARGET_POWER, val))
        self.async_set_updated_data(dict(self.data))
