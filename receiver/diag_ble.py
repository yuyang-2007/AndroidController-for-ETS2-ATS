"""临时诊断脚本 v4：验证 start_notify 后的 notify 数据流。"""
import asyncio

from bleak import BleakClient, BleakScanner

SERVICE_UUID = "0000ffd0-0000-1000-8000-00805f9b34fb"
CHAR_UUID = "0000ffd1-0000-1000-8000-00805f9b34fb"


async def find_device():
    found = {}

    def cb(device, adv):
        if SERVICE_UUID.lower() in [u.lower() for u in (adv.service_uuids or [])]:
            found[device.address] = device

    s = BleakScanner(detection_callback=cb)
    await s.start()
    await asyncio.sleep(6)
    await s.stop()
    if found:
        return next(iter(found.values()))
    return None


async def try_connect(device, kwargs):
    print(f"--- 尝试 {kwargs} ---", flush=True)
    client = BleakClient(device, timeout=12, winrt=kwargs)
    n = [0]

    def cb(_c, data):
        n[0] += 1
        if n[0] <= 5:
            print(f"  notify 包 #{n[0]}: {bytes(data).hex()}", flush=True)

    try:
        await client.connect()
        print(f"  连接成功 is_connected={client.is_connected}", flush=True)

        raw = await client.read_gatt_char(CHAR_UUID)
        print(f"  read 数据: {bytes(raw).hex()} len={len(raw)}", flush=True)

        await client.start_notify(CHAR_UUID, cb)
        print("  start_notify 完成", flush=True)
        await asyncio.sleep(4)
        print(f"  收到 {n[0]} 个 notify 包", flush=True)

        await client.disconnect()
        print("  断开", flush=True)
        return True
    except Exception as e:
        print(f"  失败: {type(e).__name__}: {e}", flush=True)
        try:
            await client.disconnect()
        except Exception:
            pass
        return False


async def main():
    device = await find_device()
    if device is None:
        print("未找到设备", flush=True)
        return
    print(f"找到设备: {device.name} {device.address}", flush=True)
    for kwargs in [
        {"address_type": "random", "use_cached_services": False},
        {"address_type": "random"},
    ]:
        ok = await try_connect(device, kwargs)
        if ok:
            print(">>> 完成", flush=True)
            return
        await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
