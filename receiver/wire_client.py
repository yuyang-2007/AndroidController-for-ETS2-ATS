"""有线传输客户端：检测 USB 连接的手机（ADB），通过 `adb forward` + TCP 读取控制帧。

链路：手机 App 的 TCP Server（端口 WIRE_PORT） → USB/ADB 转发 → 本机 127.0.0.1 → 本程序。
帧协议：[magic 0xDC][len u16 小端][payload 13 字节]，负载与 BLE notify 完全一致。
检测到 USB 手机时优先使用（更稳定），无 USB / 断流时由 main.py 自动回落到 BLE。
"""
import asyncio
import logging
import os
import shutil
import subprocess
import time
from typing import Callable, List, Optional

from ble_client import PACKET_SIZE, parse_packet
from paths import app_path

logger = logging.getLogger(__name__)

WIRE_PORT = 45450          # 与手机端 TcpServer.PORT 一致
MAGIC = 0xDC
HEADER_SIZE = 3            # magic(1) + len u16 LE(2)
FRAME_TIMEOUT = 1.5        # 单帧接收超时（秒），超时视为断流重连
MAX_FRAME_LEN = 64         # 帧长异常保护


def _adb_default() -> Optional[str]:
    """查找 adb：优先程序目录下的 adb.exe，其次系统 PATH。"""
    bundled = app_path("adb.exe")
    if os.path.exists(bundled):
        return bundled
    found = shutil.which("adb")
    return found


class WireClient:
    """后台 asyncio 线程中运行：检测设备 → forward → 读帧，断流自动重连。"""

    def __init__(
        self,
        on_packet: Callable[[float, float, float], None],
        on_status: Callable[[str], None],
        adb_path: Optional[str] = None,
        port: int = WIRE_PORT,
        packet_timeout: float = 2.0,
    ):
        self.on_packet = on_packet
        self.on_status = on_status
        self.adb_path = adb_path or _adb_default()
        self.port = port
        self.packet_timeout = packet_timeout
        self._last_pkt_ts = 0.0
        self._running = False

    # ---------- 公共 ----------
    async def run(self):
        self._running = True
        first = True
        while self._running:
            try:
                await self._run_once(first)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("有线连接失败: %s", e)
            first = False
            if self._running:
                self.on_status("未检测到 USB 手机（2 秒后重试）")
                await asyncio.sleep(2.0)

    def stop(self):
        self._running = False

    # ---------- 内部 ----------
    def _run_adb(self, *args: str) -> List[str]:
        """执行 adb 命令，返回 stdout 行。失败抛出 RuntimeError。"""
        if not self.adb_path:
            raise RuntimeError("未找到 adb，请安装 platform-tools 或将 adb.exe 放在程序目录")
        proc = subprocess.run(
            [self.adb_path, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} 失败: {proc.stderr.strip()}")
        return proc.stdout.splitlines()

    def _find_device(self) -> Optional[str]:
        """返回第一台状态为 device 的手机序列号，没有则 None。"""
        try:
            lines = self._run_adb("devices")
        except Exception as e:
            logger.warning("adb devices 不可用: %s", e)
            return None
        for line in lines:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                return parts[0]
        return None

    async def _run_once(self, first: bool = True):
        device = self._find_device()
        if device is None:
            raise ConnectionError("未检测到 USB 手机")
        self.on_status(f"检测到 USB 手机 {device}，正在建立有线通道…")
        # forward 是幂等的：重复执行会覆盖同端口映射
        self._run_adb("-s", device, "forward", f"tcp:{self.port}", f"tcp:{self.port}")

        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.on_status("有线通道已建立（优先使用）")
        self._last_pkt_ts = time.monotonic()
        try:
            while self._running:
                try:
                    header = await asyncio.wait_for(
                        reader.readexactly(HEADER_SIZE), timeout=FRAME_TIMEOUT
                    )
                except (asyncio.IncompleteReadError, asyncio.TimeoutError):
                    raise ConnectionError("有线数据流中断")
                if header[0] != MAGIC:
                    continue  # 未对齐，跳过（保持连接）
                length = header[1] | (header[2] << 8)
                if length > MAX_FRAME_LEN or length < PACKET_SIZE:
                    raise ConnectionError(f"帧长度异常: {length}")
                try:
                    payload = await asyncio.wait_for(
                        reader.readexactly(length), timeout=FRAME_TIMEOUT
                    )
                except (asyncio.IncompleteReadError, asyncio.TimeoutError):
                    raise ConnectionError("有线数据流中断")
                pkt = parse_packet(bytes(payload))
                if pkt:
                    self._last_pkt_ts = time.monotonic()
                    self.on_packet(*pkt)
                idle = time.monotonic() - self._last_pkt_ts
                if idle > self.packet_timeout:
                    raise ConnectionError(f"有线数据超时 {idle:.1f} 秒")
        finally:
            try:
                writer.close()
            except Exception:
                pass
            self.on_status("有线通道已断开")
            self._run_adb("-s", device, "forward", "--remove", f"tcp:{self.port}")
