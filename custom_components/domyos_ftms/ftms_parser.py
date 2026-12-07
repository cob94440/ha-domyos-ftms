"""Binary parsers for Bluetooth SIG FTMS (Fitness Machine Service 0x1826)."""

from __future__ import annotations

import struct
from typing import Any

from .const import MACHINE_INDOOR_BIKE, MACHINE_ROWER, MACHINE_TREADMILL


def detect_machine_type(service_data: bytes | None) -> str | None:
    """Detect FTMS machine type from 0x1826 advertisement service data.

    Byte 0: Flags (bit 0 = Fitness Machine Available)
    Bytes 1..2: Fitness Machine Type (uint16 LE bitfield):
      bit 0 (0x0001): Treadmill
      bit 1 (0x0002): Cross Trainer
      bit 2 (0x0004): Step Climber
      bit 3 (0x0008): Stair Climber
      bit 4 (0x0010): Rower
      bit 5 (0x0020): Indoor Bike
    """
    if not service_data or len(service_data) < 3:
        return None
    machine_bits = struct.unpack_from("<H", service_data, 1)[0]
    if machine_bits & 0x0001:
        return MACHINE_TREADMILL
    if machine_bits & 0x0010:
        return MACHINE_ROWER
    if machine_bits & 0x0020:
        return MACHINE_INDOOR_BIKE
    return None


def _read_uint24(data: bytes, offset: int) -> int:
    return data[offset] | (data[offset + 1] << 8) | (data[offset + 2] << 16)


def parse_treadmill_data(data: bytes) -> dict[str, Any]:
    """Parse FTMS Treadmill Data (0x2ACD)."""
    if len(data) < 2:
        return {}
    flags = struct.unpack_from("<H", data, 0)[0]
    offset = 2
    out: dict[str, Any] = {}

    # Bit 0 == 0 means Instantaneous Speed IS present
    if not (flags & (1 << 0)) and offset + 2 <= len(data):
        out["speed"] = round(struct.unpack_from("<H", data, offset)[0] * 0.01, 2)
        offset += 2

    # Bit 1: Average Speed
    if (flags & (1 << 1)) and offset + 2 <= len(data):
        out["average_speed"] = round(
            struct.unpack_from("<H", data, offset)[0] * 0.01, 2
        )
        offset += 2

    # Bit 2: Total Distance (uint24, meters -> km)
    if (flags & (1 << 2)) and offset + 3 <= len(data):
        out["distance"] = round(_read_uint24(data, offset) / 1000.0, 3)
        offset += 3

    # Bit 3: Inclination (sint16, 0.1%) & Ramp Angle (sint16, 0.1 deg)
    if (flags & (1 << 3)) and offset + 4 <= len(data):
        incline = struct.unpack_from("<h", data, offset)[0]
        if incline != 0x7FFF:
            out["inclination"] = round(incline * 0.1, 1)
        offset += 4

    # Bit 4: Elevation Gain (positive uint16, negative uint16)
    if (flags & (1 << 4)) and offset + 4 <= len(data):
        out["elevation_gain"] = round(
            struct.unpack_from("<H", data, offset)[0] * 0.1, 1
        )
        offset += 4

    # Bit 5: Instantaneous Pace (uint8, 0.1 km/m)
    if (flags & (1 << 5)) and offset + 1 <= len(data):
        offset += 1

    # Bit 6: Average Pace (uint8)
    if (flags & (1 << 6)) and offset + 1 <= len(data):
        offset += 1

    # Bit 7: Expended Energy (total uint16, per hour uint16, per min uint8)
    if (flags & (1 << 7)) and offset + 5 <= len(data):
        total_kcal = struct.unpack_from("<H", data, offset)[0]
        if total_kcal != 0xFFFF:
            out["calories"] = total_kcal
        offset += 5

    # Bit 8: Heart Rate (uint8, bpm)
    if (flags & (1 << 8)) and offset + 1 <= len(data):
        hr = data[offset]
        if hr > 0:
            out["heart_rate"] = hr
        offset += 1

    # Bit 9: Metabolic Equivalent (uint8)
    if (flags & (1 << 9)) and offset + 1 <= len(data):
        offset += 1

    # Bit 10: Elapsed Time (uint16, seconds)
    if (flags & (1 << 10)) and offset + 2 <= len(data):
        out["elapsed_time"] = struct.unpack_from("<H", data, offset)[0]
        offset += 2

    # Bit 11: Remaining Time (uint16, seconds)
    if (flags & (1 << 11)) and offset + 2 <= len(data):
        offset += 2

    # Bit 12: Force on Belt (sint16) & Power Output (sint16)
    if (flags & (1 << 12)) and offset + 4 <= len(data):
        power = struct.unpack_from("<h", data, offset + 2)[0]
        if power >= 0:
            out["power"] = power
        offset += 4

    return out


def parse_indoor_bike_data(data: bytes) -> dict[str, Any]:
    """Parse FTMS Indoor Bike Data (0x2AD2)."""
    if len(data) < 2:
        return {}
    flags = struct.unpack_from("<H", data, 0)[0]
    offset = 2
    out: dict[str, Any] = {}

    # Bit 0 == 0 means Instantaneous Speed IS present (uint16, 0.01 km/h)
    if not (flags & (1 << 0)) and offset + 2 <= len(data):
        out["speed"] = round(struct.unpack_from("<H", data, offset)[0] * 0.01, 2)
        offset += 2

    # Bit 1: Average Speed
    if (flags & (1 << 1)) and offset + 2 <= len(data):
        out["average_speed"] = round(
            struct.unpack_from("<H", data, offset)[0] * 0.01, 2
        )
        offset += 2

    # Bit 2: Instantaneous Cadence (uint16, 0.5 rpm)
    if (flags & (1 << 2)) and offset + 2 <= len(data):
        out["cadence"] = round(struct.unpack_from("<H", data, offset)[0] * 0.5, 1)
        offset += 2

    # Bit 3: Average Cadence
    if (flags & (1 << 3)) and offset + 2 <= len(data):
        offset += 2

    # Bit 4: Total Distance (uint24, meters -> km)
    if (flags & (1 << 4)) and offset + 3 <= len(data):
        out["distance"] = round(_read_uint24(data, offset) / 1000.0, 3)
        offset += 3

    # Bit 5: Resistance Level (sint16, unitless)
    if (flags & (1 << 5)) and offset + 2 <= len(data):
        out["resistance"] = struct.unpack_from("<h", data, offset)[0]
        offset += 2

    # Bit 6: Instantaneous Power (sint16, Watts)
    if (flags & (1 << 6)) and offset + 2 <= len(data):
        out["power"] = max(0, struct.unpack_from("<h", data, offset)[0])
        offset += 2

    # Bit 7: Average Power (sint16, Watts)
    if (flags & (1 << 7)) and offset + 2 <= len(data):
        out["average_power"] = max(0, struct.unpack_from("<h", data, offset)[0])
        offset += 2

    # Bit 8: Expended Energy (total uint16, per hour uint16, per min uint8)
    if (flags & (1 << 8)) and offset + 5 <= len(data):
        total_kcal = struct.unpack_from("<H", data, offset)[0]
        if total_kcal != 0xFFFF:
            out["calories"] = total_kcal
        offset += 5

    # Bit 9: Heart Rate (uint8, bpm)
    if (flags & (1 << 9)) and offset + 1 <= len(data):
        hr = data[offset]
        if hr > 0:
            out["heart_rate"] = hr
        offset += 1

    # Bit 10: Metabolic Equivalent (uint8)
    if (flags & (1 << 10)) and offset + 1 <= len(data):
        offset += 1

    # Bit 11: Elapsed Time (uint16, seconds)
    if (flags & (1 << 11)) and offset + 2 <= len(data):
        out["elapsed_time"] = struct.unpack_from("<H", data, offset)[0]
        offset += 2

    return out


def parse_rower_data(data: bytes) -> dict[str, Any]:
    """Parse FTMS Rower Data (0x2AD1)."""
    if len(data) < 2:
        return {}
    flags = struct.unpack_from("<H", data, 0)[0]
    offset = 2
    out: dict[str, Any] = {}

    # Bit 0 == 0 means Stroke Rate (uint8, 0.5 spm) & Stroke Count (uint16) ARE present
    if not (flags & (1 << 0)) and offset + 3 <= len(data):
        out["cadence"] = round(data[offset] * 0.5, 1)
        out["stroke_count"] = struct.unpack_from("<H", data, offset + 1)[0]
        offset += 3

    # Bit 1: Average Stroke Rate (uint8, 0.5 spm)
    if (flags & (1 << 1)) and offset + 1 <= len(data):
        offset += 1

    # Bit 2: Total Distance (uint24, meters -> km)
    if (flags & (1 << 2)) and offset + 3 <= len(data):
        out["distance"] = round(_read_uint24(data, offset) / 1000.0, 3)
        offset += 3

    # Bit 3: Instantaneous Pace (uint16, seconds / 500m) -> also derive km/h
    if (flags & (1 << 3)) and offset + 2 <= len(data):
        pace_500 = struct.unpack_from("<H", data, offset)[0]
        out["pace_500m"] = pace_500
        out["speed"] = round(1800.0 / pace_500, 2) if pace_500 > 0 else 0.0
        offset += 2

    # Bit 4: Average Pace (uint16, seconds / 500m)
    if (flags & (1 << 4)) and offset + 2 <= len(data):
        offset += 2

    # Bit 5: Instantaneous Power (sint16, Watts)
    if (flags & (1 << 5)) and offset + 2 <= len(data):
        out["power"] = max(0, struct.unpack_from("<h", data, offset)[0])
        offset += 2

    # Bit 6: Average Power (sint16, Watts)
    if (flags & (1 << 6)) and offset + 2 <= len(data):
        out["average_power"] = max(0, struct.unpack_from("<h", data, offset)[0])
        offset += 2

    # Bit 7: Resistance Level (sint16)
    if (flags & (1 << 7)) and offset + 2 <= len(data):
        out["resistance"] = struct.unpack_from("<h", data, offset)[0]
        offset += 2

    # Bit 8: Expended Energy (total uint16, per hour uint16, per min uint8)
    if (flags & (1 << 8)) and offset + 5 <= len(data):
        total_kcal = struct.unpack_from("<H", data, offset)[0]
        if total_kcal != 0xFFFF:
            out["calories"] = total_kcal
        offset += 5

    # Bit 9: Heart Rate (uint8, bpm)
    if (flags & (1 << 9)) and offset + 1 <= len(data):
        hr = data[offset]
        if hr > 0:
            out["heart_rate"] = hr
        offset += 1

    # Bit 10: Metabolic Equivalent (uint8)
    if (flags & (1 << 10)) and offset + 1 <= len(data):
        offset += 1

    # Bit 11: Elapsed Time (uint16, seconds)
    if (flags & (1 << 11)) and offset + 2 <= len(data):
        out["elapsed_time"] = struct.unpack_from("<H", data, offset)[0]
        offset += 2

    return out


def parse_ftms_payload(machine_type: str, data: bytes) -> dict[str, Any]:
    """Dispatch FTMS notification payload to the matching parser."""
    if machine_type == MACHINE_TREADMILL:
        return parse_treadmill_data(data)
    if machine_type == MACHINE_ROWER:
        return parse_rower_data(data)
    return parse_indoor_bike_data(data)
