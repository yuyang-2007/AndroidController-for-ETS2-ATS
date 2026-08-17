"""DriveController 电脑端接收程序入口。

数据流：手机 App --有线(USB/ADB) 或 BLE notify 50Hz--> 本程序 --> vJoy 虚拟手柄 --> 欧卡2/美卡
传输策略：检测到 USB 手机时优先用有线通道（更稳定），无 USB / 有线断流时自动回落 BLE。
所有文件（配置/日志/adb）均定位到程序所在目录，可随意移动、可打包分发。
"""
import asyncio
import json
import logging
import os
import sys
import threading
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from ble_client import BleClient
from dashboard import Dashboard
from paths import app_path
from vjoy_writer import VJOY_AXIS, VJoyWriter
from wire_client import WireClient

# 日志：控制台 + 程序目录 run.log（打包后无控制台窗口也能查日志）
log_file = app_path("run.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(log_file, encoding="utf-8"),
    ],
)
logger = logging.getLogger("main")
logger.info("程序目录: %s", app_path())

REFRESH_INTERVAL_MS = 20  # 仪表盘与 vJoy 刷新频率（50Hz）
STALL_TIMEOUT_S = 1.0  # 超过该时长没收到数据包即认为断流，vJoy 归零防失控


def load_config(path: str = "config.json") -> dict:
    default = {
        "vjoy_device_id": 1,
        "axis_map": {"steer": "X", "throttle": "Y", "brake": "RZ"},
        "target_address": "",
        "prefer_usb": True,   # 检测到 USB 手机时优先有线传输
        "wire_port": 45450,   # 与手机端 TcpServer.PORT 一致
        "adb_path": "",       # 留空则自动查找（程序目录 adb.exe -> 系统 PATH）
    }
    try:
        with open(path, "r", encoding="utf-8") as f:
            default.update(json.load(f))
    except FileNotFoundError:
        pass
    except json.JSONDecodeError as e:
        logger.warning("config.json 解析失败，使用默认配置: %s", e)
    return default


def main():
    cfg = load_config(app_path("config.json"))
    app = QApplication(sys.argv)
    dashboard = Dashboard(cfg)
    dashboard.show()

    # ---- vJoy ----
    vjoy = None
    try:
        vjoy = VJoyWriter(device_id=int(cfg["vjoy_device_id"]))
        if vjoy.acquire():
            dashboard.set_vjoy_status(True)
        else:
            dashboard.set_vjoy_status(False, "设备被占用或驱动异常")
    except Exception as e:
        logger.error("vJoy 初始化失败: %s", e)
        dashboard.set_vjoy_status(False, str(e))

    # ---- 共享状态（后台线程写入，Qt 定时器读取） ----
    state = {"steer": 0.0, "throttle": 0.0, "brake": 0.0}
    _last_pkt = {"steer": 0.0, "throttle": 0.0, "brake": 0.0}
    _last_pkt_ts = {"t": 0.0}     # 最近一次收到数据包的时刻（monotonic）
    _wire_last_ts = {"t": 0.0}    # 最近一次有线通道收到数据的时刻（monotonic）

    def on_packet(steer: float, throttle: float, brake: float):
        _last_pkt_ts["t"] = time.monotonic()
        state["steer"], state["throttle"], state["brake"] = steer, throttle, brake
        # 调试日志：数据明显变化时打印（50Hz 下避免刷屏）
        if (
            abs(steer - _last_pkt["steer"]) > 0.02
            or abs(throttle - _last_pkt["throttle"]) > 0.02
            or abs(brake - _last_pkt["brake"]) > 0.02
        ):
            logger.info(
                "pkt steer=%.3f throttle=%.3f brake=%.3f", steer, throttle, brake
            )
            _last_pkt.update(steer=steer, throttle=throttle, brake=brake)

    # 有线通道与 BLE 通道收到的是同一份数据（值相同），后写入的覆盖即可；
    # 传输方式标签由「有线是否最近活跃」决定。
    def on_packet_wire(steer: float, throttle: float, brake: float):
        _wire_last_ts["t"] = time.monotonic()
        on_packet(steer, throttle, brake)

    def on_packet_ble(steer: float, throttle: float, brake: float):
        on_packet(steer, throttle, brake)

    def refresh():
        # 断流检测：超过 STALL_TIMEOUT_S 没收到数据包 → vJoy 归零，防止游戏内车辆失控
        stalled = _last_pkt_ts["t"] > 0 and time.monotonic() - _last_pkt_ts["t"] > STALL_TIMEOUT_S
        # 传输方式：有线最近 0.5 秒内有数据即为有线模式
        wire_active = _wire_last_ts["t"] > 0 and time.monotonic() - _wire_last_ts["t"] < 0.5
        dashboard.set_transport(wire_active)
        if stalled:
            dashboard.set_stall(True)
            if vjoy is not None:
                try:
                    am = cfg["axis_map"]
                    vjoy.set_axis(VJOY_AXIS[am["steer"]], 0.5)  # 方向盘回中
                    vjoy.set_axis(VJOY_AXIS[am["throttle"]], 0.0)
                    vjoy.set_axis(VJOY_AXIS[am["brake"]], 0.0)
                except Exception as e:
                    logger.warning("vJoy 归零失败: %s", e)
            return
        dashboard.set_stall(False)
        steer, throttle, brake = state["steer"], state["throttle"], state["brake"]
        dashboard.update_data(steer, throttle, brake)
        if vjoy is not None:
            try:
                am = cfg["axis_map"]
                # 方向盘 -1..1 -> 0..1；油门/刹车 0..1 原样写入
                vjoy.set_axis(VJOY_AXIS[am["steer"]], (steer + 1) / 2)
                vjoy.set_axis(VJOY_AXIS[am["throttle"]], throttle)
                vjoy.set_axis(VJOY_AXIS[am["brake"]], brake)
            except Exception as e:
                logger.warning("vJoy 写入失败: %s", e)

    timer = QTimer()
    timer.timeout.connect(refresh)
    timer.start(REFRESH_INTERVAL_MS)

    # ---- BLE 后台线程（始终运行，作为有线断开时的兜底） ----
    def on_status_ble(msg: str):
        logger.info("BLE: %s", msg)
        dashboard.set_status(msg)

    ble = BleClient(on_packet_ble, on_status_ble, address=cfg.get("target_address") or None)

    def run_ble():
        asyncio.run(ble.run())

    thread_ble = threading.Thread(target=run_ble, daemon=True)
    thread_ble.start()

    # ---- 有线后台线程（检测到 USB 手机时自动接管数据源） ----
    def on_status_wire(msg: str):
        logger.info("有线: %s", msg)
        dashboard.set_status(msg)

    wire = None
    thread_wire = None

    def run_wire():
        asyncio.run(wire.run())

    if cfg.get("prefer_usb", True):
        wire = WireClient(
            on_packet_wire,
            on_status_wire,
            adb_path=cfg.get("adb_path") or None,
            port=int(cfg.get("wire_port", 45450)),
        )
        thread_wire = threading.Thread(target=run_wire, daemon=True)
        thread_wire.start()
    else:
        logger.info("配置 prefer_usb=false，仅使用蓝牙传输")

    def on_quit():
        ble.stop()
        if wire is not None:
            wire.stop()
        if vjoy is not None:
            vjoy.release()

    app.aboutToQuit.connect(on_quit)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
