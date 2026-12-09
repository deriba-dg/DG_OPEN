import struct

from tune_experiment.device.packet import CONFIG_SENTINEL, parse, to_microvolts


def test_config_packet():
    p = parse(struct.pack("<IHH", CONFIG_SENTINEL, 1, 2400))
    assert p.is_config and p.config_full_scale_mv == 2400


def test_data_packet_10_samples():
    samples = list(range(2040, 2050))
    p = parse(struct.pack("<IH10H", 1234, 10, *samples))
    assert not p.is_config and p.seq == 1234 and p.samples == samples


def test_short_packet_rejected():
    assert parse(b"\x00\x01") is None
    assert parse(struct.pack("<IH", 0, 5) + b"\x00\x00") is None


def test_microvolts():
    assert to_microvolts(2048) == 0
    assert abs(to_microvolts(2048 + 4096 // 3600, 3600) - (4096 // 3600) * 3600 / 4096) < 1e-9
