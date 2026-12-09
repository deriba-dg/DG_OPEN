from .base import Device
from .simulated import SimulatedDevice

__all__ = ["Device", "SimulatedDevice", "BleDevice", "scan"]


def __getattr__(name):
    # bleak is imported lazily so analysis-only use doesn't need Bluetooth
    if name in ("BleDevice", "scan"):
        from . import ble
        return getattr(ble, name)
    raise AttributeError(name)
