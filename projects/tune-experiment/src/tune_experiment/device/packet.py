"""TUNE BLE wire format (as sent by the TUNE firmware and read by the TUNE app).

Header (6 bytes): uint32 LE seqStart, uint16 LE count, then count × uint16 LE samples.
Config packet (sent once on connect): seqStart = 0xFFFFFFFF, count = 1,
samples[0] = SAADC full scale in mV. Firmware variants send 5 or 10 samples.

µV = (adc − 2048) × fullScaleMv / 4096   (TUNE's normalised device unit)
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

CONFIG_SENTINEL = 0xFFFFFFFF
HEADER = 6
ADC_RESOLUTION = 4096
DEFAULT_FULL_SCALE_MV = 3600
SAMPLE_RATE = 500

NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_NOTIFY = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"


@dataclass
class Packet:
    seq: int
    samples: list[int]
    config_full_scale_mv: int | None = None

    @property
    def is_config(self) -> bool:
        return self.config_full_scale_mv is not None


def parse(data: bytes) -> Packet | None:
    if len(data) < HEADER:
        return None
    seq, count = struct.unpack_from("<IH", data, 0)
    if seq == CONFIG_SENTINEL:
        if len(data) < HEADER + 2:
            return None
        (fs_mv,) = struct.unpack_from("<H", data, HEADER)
        return Packet(seq, [], config_full_scale_mv=fs_mv)
    if len(data) < HEADER + 2 * count:
        return None
    samples = list(struct.unpack_from(f"<{count}H", data, HEADER))
    return Packet(seq, samples)


def to_microvolts(adc: int, full_scale_mv: int = DEFAULT_FULL_SCALE_MV) -> float:
    return (adc - 2048) * full_scale_mv / ADC_RESOLUTION
