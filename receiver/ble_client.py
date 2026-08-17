"""BLE 客户端：扫描手机外设、连接、订阅 notify、解析 13 字节控制数据包。"""
import asyncio
import logging
import struct
import time
from typing import Callable, Optional, Tuple

from bleak import BleakClient, BleakScanner

logger = logging.getLogger(__name__)

SERVICE_UUID = "0000ffd0-0000-1000-8000-00805f9b34fb"
CHAR_UUID = "0000ffd1-0000-1000-8000-00805f9b34fb"
PACKET_SIZE = 13

Packet = Tuple[float, float, float]  # (steer, throttle, brake)


def parse_packet(data: bytes) -> Optional[Packet]:
    """解析手机端协议包：[version=1][steer f32][throttle f32][brake f32]（小端）。"""
    if len(data) < PACKET_SIZE or data[0] != 1:
        return None
    steer, throttle, brake = struct.unpack_from("<fff", data, 1)
    return steer, throttle, brake


class BleClient:
    """后台 asyncio 线程中运行，负责扫描/连接/订阅，断开后自动重连。"""

    def __init__(
        self,
        on_packet: Callable[[float, float, float], None],
        on_status: Callable[[str], None],
        address: Optional[str] = None,
        packet_timeout: float = 2.0,
    ):
        self.on_packet = on_packet
        self.on_status = on_status
        self.address = address
        self.packet_timeout = packet_timeout
        self._last_pkt_ts = 0.0  # 最近一次收到数据包的时刻（monotonic），0=未初始化
        self._running = False

    async def run(self):
        self._running = True
        first = True
        while self._running:
            try:
                await self._connect_once(first)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("连接失败: %s", e)
            first = False
            if self._running:
                self.on_status("未连接（2 秒后重连）")
                await asyncio.sleep(2.0)

    async def _find_device(self, scan_seconds: float = 6.0):
        """与 diag_ble.py 相同的扫描方式：detection_callback 按 service UUID 匹配。"""
        found = {}

        def cb(device, adv):
            uuids = adv.service_uuids or []
            if SERVICE_UUID.lower() in [u.lower() for u in uuids]:
                found[device.address] = device

        s = BleakScanner(detection_callback=cb)
        await s.start()
        await asyncio.sleep(scan_seconds)
        await s.stop()
        if found:
            return next(iter(found.values()))
        return None

    async def _connect_once(self, first: bool = True):
        self.on_status("正在扫描 DriveController 手机…")
        device = await self._find_device(6.0 if first else 2.0)
        if device is None:
            raise ConnectionError("未发现手机外设，请确认 App 已打开且界面可见")

        self.on_status(f"正在连接 {device.name or device.address}…")
        # 与 diag_ble.py 验证过的参数一致：随机地址 + 禁用服务缓存
        winrt_kwargs = {"address_type": "random", "use_cached_services": False}
        client = BleakClient(device, timeout=12, winrt=winrt_kwargs)
        await client.connect()
        self.on_status(f"已连接 {device.name or device.address}")
        try:
            # winrt 后端连接后服务列表异步填充，轮询等待目标特征出现（最多 5 秒）
            char = None
            for _ in range(20):
                for s in client.services:
                    for c in s.characteristics:
                        if c.uuid.lower() == CHAR_UUID.lower():
                            char = c
                            break
                if char is not None:
                    break
                await asyncio.sleep(0.25)
            if char is None:
                raise ConnectionError(
                    f"服务发现失败：未找到特征 {CHAR_UUID}"
                )
            logger.info("服务发现完成")
            # 直接使用已定位的特征对象，避免用 UUID 二次查找时
            # 因系统蓝牙缓存出现重复特征（Multiple Characteristics）而失败
            raw = await client.read_gatt_char(char)
            logger.info("read 数据: %s", bytes(raw).hex())
            # 订阅完成起开始计时；即使一直没收到包，也会在 packet_timeout 后触发重连
            self._last_pkt_ts = time.monotonic()
            await client.start_notify(char, self._notify)
            logger.info("notify 订阅完成")
            while self._running and client.is_connected:
                idle = time.monotonic() - self._last_pkt_ts
                if idle > self.packet_timeout:
                    logger.warning("数据流中断 %.1f 秒，主动断开重连", idle)
                    self.on_status(f"数据流中断 {idle:.0f} 秒，正在重连…")
                    break
                await asyncio.sleep(0.5)
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass
            self.on_status("已断开，正在重连…")

    def _notify(self, _char, data: bytearray):
        self._last_pkt_ts = time.monotonic()
        pkt = parse_packet(bytes(data))
        if pkt:
            self.on_packet(*pkt)

    def stop(self):
        self._running = False
