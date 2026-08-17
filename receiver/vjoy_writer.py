"""vJoy 写入器：通过 ctypes 直接调用 vJoyInterface.dll 写入虚拟手柄轴。"""
import ctypes
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

# vJoy 轴常量（SetAxis 的 axis 参数）
VJOY_AXIS = {
    "X": 0x30,
    "Y": 0x31,
    "Z": 0x32,
    "RX": 0x33,
    "RY": 0x34,
    "RZ": 0x35,
    "SLIDER0": 0x36,
    "SLIDER1": 0x37,
}

DEFAULT_DLL_PATHS = [
    r"C:\Program Files\vJoy\x64\vJoyInterface.dll",
    r"C:\Program Files\vJoy\x86\vJoyInterface.dll",
]


class VJoyError(Exception):
    pass


class VJoyWriter:
    """封装 vJoyInterface.dll 的加载、设备获取与轴写入。"""

    def __init__(self, dll_path: Optional[str] = None, device_id: int = 1):
        self.device_id = device_id
        self._dll = None
        self._acquired = False
        self._fail_count = 0  # 连续写入失败次数（用于控制日志频率）

        paths = [dll_path] if dll_path else DEFAULT_DLL_PATHS
        for p in paths:
            if p and os.path.isfile(p):
                try:
                    self._dll = ctypes.WinDLL(p)
                    break
                except OSError:
                    continue
        if self._dll is None:
            raise VJoyError("找不到 vJoyInterface.dll，请确认 vJoy 已安装且当前为 64 位 Python")

    def _fn(self, name: str, restype, argtypes):
        f = getattr(self._dll, name)
        f.restype = restype
        f.argtypes = argtypes
        return f

    def acquire(self) -> bool:
        if self._dll is None:
            return False
        enabled = self._fn("vJoyEnabled", ctypes.c_bool, [])
        if not enabled():
            logger.warning("vJoy 驱动未启用（驱动服务可能未运行）")
            return False

        driver_version = self._fn("GetvJoyVersion", ctypes.c_ushort, [])()
        logger.info("vJoy 驱动版本: %d.%d.%d", driver_version >> 8, (driver_version >> 4) & 0xF, driver_version & 0xF)

        acquire = self._fn("AcquireVJD", ctypes.c_bool, [ctypes.c_uint])
        self._acquired = acquire(self.device_id)
        if not self._acquired:
            logger.warning("AcquireVJD 失败：设备 %d 可能不存在或已被占用", self.device_id)
        else:
            logger.info("vJoy 设备 %d 已获取", self.device_id)
        return self._acquired

    def _status(self) -> int:
        """查询设备状态（GetVJDStatus）；出错返回 -1。"""
        try:
            status = self._fn("GetVJDStatus", ctypes.c_uint, [ctypes.c_uint])
            return status(self.device_id)
        except Exception:
            return -1

    def ensure_acquired(self) -> bool:
        """确保设备处于已获取状态；若 acquire 被系统静默释放则重新获取。"""
        if self._dll is None:
            return False
        st = self._status()
        if st == 0:  # VJD_STAT_OWN：本进程已拥有
            return True
        # FREE/BUSY 均尝试获取（vJoy 支持多进程共享同一设备）
        acquire = self._fn("AcquireVJD", ctypes.c_bool, [ctypes.c_uint])
        self._acquired = acquire(self.device_id)
        if not self._acquired:
            logger.warning("重新获取 vJoy 设备 %d 失败（状态 %d）", self.device_id, st)
        else:
            logger.info("vJoy 设备 %d 已重新获取", self.device_id)
        return self._acquired

    def set_axis(self, axis_code: int, value: float) -> bool:
        """写入一个轴。value: 0.0(最小) .. 0.5(中位) .. 1.0(最大)。
        acquire 丢失时自动重新获取并重试一次。"""
        if self._dll is None:
            return False
        if not self._acquired and not self.ensure_acquired():
            return False
        v = int(round(value * 32767))
        set_axis = self._fn("SetAxis", ctypes.c_bool, [ctypes.c_int, ctypes.c_uint, ctypes.c_uint])
        ok = set_axis(v, self.device_id, axis_code)
        if not ok:
            # 写入失败：大概率是 acquire 被系统静默释放，重新获取后再试一次
            if self._fail_count == 0:
                logger.warning("SetAxis 失败，尝试重新获取 vJoy 设备 %d", self.device_id)
            if self.ensure_acquired():
                ok = set_axis(v, self.device_id, axis_code)
            if not ok:
                self._fail_count += 1
                if self._fail_count in (1, 10, 50, 100, 500):
                    logger.error(
                        "vJoy SetAxis 连续失败 %d 次，设备 %d 可能不可用（请检查 vJoy 配置器/驱动）",
                        self._fail_count, self.device_id,
                    )
            else:
                logger.info("vJoy 设备 %d 写入已恢复", self.device_id)
                self._fail_count = 0
        else:
            self._fail_count = 0
        return ok

    def release(self):
        if self._acquired and self._dll is not None:
            try:
                relinquish = self._fn("RelinquishVJD", ctypes.c_bool, [ctypes.c_uint])
                relinquish(self.device_id)
            except Exception:
                pass
            self._acquired = False
            logger.info("vJoy 设备 %d 已释放", self.device_id)
