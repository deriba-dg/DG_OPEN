"""このリポジトリのコードを使わずに、TUNE デバイスから直接読む最小の例（bleak だけ）。
別の言語や環境に移植するときの参考に。

    pip install bleak
    python examples/04_raw_bleak.py

通信の仕様:
  * Nordic UART Service  6E400001-B5A3-F393-E0A9-E50E24DCCA9E
    Notify 特性          6E400003-B5A3-F393-E0A9-E50E24DCCA9E
  * パケット（リトルエンディアン）
      uint32 seq_start   このパケットの最初のサンプルの通し番号
      uint16 count       サンプル数（5 または 10）
      uint16 × count     ADC 値（12 bit, 0–4095）
  * 設定パケット: seq_start = 0xFFFFFFFF のとき、続く uint16 がフルスケール（mV）。接続直後に 1 回
  * µV = (adc − 2048) × full_scale_mV / 4096   （既定の full_scale_mV は 3600）
  * サンプリング周波数 500 Hz。seq_start の飛びでパケットの欠落がわかる
"""
import asyncio
import struct

from bleak import BleakClient, BleakScanner

NUS_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_NOTIFY = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
full_scale_mv = 3600


def on_packet(_char, data: bytearray) -> None:
    global full_scale_mv
    seq, count = struct.unpack_from("<IH", data, 0)
    if seq == 0xFFFFFFFF:  # 設定パケット
        (full_scale_mv,) = struct.unpack_from("<H", data, 6)
        print("full scale:", full_scale_mv, "mV")
        return
    adc = struct.unpack_from(f"<{count}H", data, 6)
    uv = [(a - 2048) * full_scale_mv / 4096 for a in adc]
    print(seq, " ".join(f"{v:8.1f}" for v in uv))


async def main() -> None:
    devices = await BleakScanner.discover(timeout=5.0, return_adv=True)
    target = next((d for d, adv in devices.values()
                   if NUS_SERVICE in [u.lower() for u in adv.service_uuids] or (d.name or "").startswith("XIAO")), None)
    if target is None:
        raise SystemExit("TUNE デバイスが見つかりません")
    async with BleakClient(target) as client:
        await client.start_notify(NUS_NOTIFY, on_packet)
        await asyncio.sleep(10)  # 10 秒間、受け取った値を表示


asyncio.run(main())
