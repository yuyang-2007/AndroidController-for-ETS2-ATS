"""PySide6 实时仪表盘：连接状态、方向盘表盘、油门/刹车条、原始数值与 vJoy 轴映射配置。"""
import json
import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from paths import app_path

VJOY_AXIS_NAMES = ["X", "Y", "Z", "RX", "RY", "RZ", "SLIDER0", "SLIDER1"]

STYLE = """
QWidget { background: #0d1b0f; color: #eaffea; font-size: 14px; }
QLabel { background: transparent; }
QComboBox, QSpinBox, QLineEdit {
    background: #16281a; border: 1px solid #3a5c3a; border-radius: 6px;
    padding: 4px 8px; min-width: 80px;
}
QPushButton {
    background: #2e7d32; border: none; border-radius: 6px;
    padding: 6px 18px; color: white; font-weight: bold;
}
QPushButton:hover { background: #388e3c; }
QProgressBar {
    border: 1px solid #3a5c3a; border-radius: 10px;
    background: #16281a; text-align: center;
}
#throttleBar::chunk { background: qlineargradient(x1:0, y1:1, x2:0, y2:0, stop:0 #1b5e20, stop:1 #4caf50); border-radius: 10px; }
#brakeBar::chunk { background: qlineargradient(x1:0, y1:1, x2:0, y2:0, stop:0 #b71c1c, stop:1 #f44336); border-radius: 10px; }
"""


class SteeringGauge(QWidget):
    """方向盘表盘：指针随 steer(-1..1) 在 ±90° 间摆动。"""

    def __init__(self):
        super().__init__()
        self._steer = 0.0
        self.setMinimumSize(260, 170)

    def set_steer(self, v: float):
        self._steer = v
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h * 0.86
        radius = min(w, h) * 0.42

        # 轨道半圆（从 9 点经 12 点到 3 点，Qt 角度 180°→0°）
        pen = QPen(QColor(0x3A, 0x5C, 0x3A), 3)
        p.setPen(pen)
        p.drawArc(int(cx - radius), int(cy - radius), int(radius * 2), int(radius * 2), 180 * 16, -180 * 16)

        # 左右刻度线（±90° 位置）
        for deg in (-135, -45):
            rad = math.radians(deg)
            x1 = cx + math.cos(rad) * (radius - 6)
            y1 = cy + math.sin(rad) * (radius - 6)
            x2 = cx + math.cos(rad) * (radius + 8)
            y2 = cy + math.sin(rad) * (radius + 8)
            p.setPen(QPen(QColor(0x8B, 0xC3, 0x4A), 3))
            p.drawLine(int(x1), int(y1), int(x2), int(y2))

        # 指针：steer=0 指上（-90°），-1 左满（-135°），+1 右满（-45°）
        angle = -90 + self._steer * 45
        rad = math.radians(angle)
        px = cx + math.cos(rad) * radius
        py = cy + math.sin(rad) * radius
        p.setPen(QPen(QColor(0x4C, 0xAF, 0x50), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(int(cx), int(cy), int(px), int(py))

        # 中心圆点
        p.setBrush(QColor(0x4C, 0xAF, 0x50))
        p.setPen(Qt.NoPen)
        p.drawEllipse(int(cx - 6), int(cy - 6), 12, 12)

        # 中间数值
        p.setPen(QColor(0xFF, 0xFF, 0xFF))
        f = p.font()
        f.setPointSize(11)
        f.setBold(True)
        p.setFont(f)
        p.drawText(0, int(cy - radius - 24), int(w), 24, Qt.AlignCenter, f"方向盘 {self._steer * 90:+.0f}°")


class AxisBar(QWidget):
    """竖向进度条 + 数值标签的组合控件。"""

    def __init__(self, title: str, obj_name: str, color: str):
        super().__init__()
        self._color = color
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(title_label)

        self.bar = QProgressBar()
        self.bar.setOrientation(Qt.Vertical)
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setObjectName(obj_name)
        self.bar.setMinimumHeight(140)
        layout.addWidget(self.bar, 1)

        self.value_label = QLabel("0%")
        self.value_label.setAlignment(Qt.AlignCenter)
        self.value_label.setStyleSheet(f"color: {color}; font-weight: bold;")
        layout.addWidget(self.value_label)

    def set_value(self, v: float):
        v = max(0.0, min(1.0, v))
        self.bar.setValue(int(v * 1000))
        self.value_label.setText(f"{v * 100:.0f}%")


class Dashboard(QWidget):
    """主仪表盘窗口。"""

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        self.setWindowTitle("DriveController 接收端")
        self.resize(720, 420)
        self.setStyleSheet(STYLE)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # ---- 状态栏 ----
        status_row = QHBoxLayout()
        self.transport_label = QLabel("蓝牙")
        self.transport_label.setStyleSheet(
            "color: #64b5f6; border: 1px solid #64b5f6; border-radius: 8px;"
            "padding: 2px 10px; font-weight: bold;"
        )
        status_row.addWidget(self.transport_label)
        self.status_label = QLabel("● 未连接")
        self.status_label.setStyleSheet("color: #ffb74d; font-weight: bold;")
        self.vjoy_label = QLabel("vJoy: --")
        self.vjoy_label.setStyleSheet("color: #90a4ae;")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        self.stall_label = QLabel("")
        self.stall_label.setStyleSheet("color: #f44336; font-weight: bold;")
        status_row.addWidget(self.stall_label)
        status_row.addWidget(self.vjoy_label)
        root.addLayout(status_row)

        # ---- 中间：表盘 + 条 ----
        center = QHBoxLayout()
        center.setSpacing(24)
        self.gauge = SteeringGauge()
        self.throttle_bar = AxisBar("油门", "throttleBar", "#4caf50")
        self.brake_bar = AxisBar("刹车", "brakeBar", "#f44336")
        center.addWidget(self.gauge, 3)
        center.addWidget(self.throttle_bar, 1)
        center.addWidget(self.brake_bar, 1)
        root.addLayout(center, 1)

        # ---- 原始值 ----
        raw = QHBoxLayout()
        self.raw_label = QLabel("steer=0.00  throttle=0.00  brake=0.00")
        self.raw_label.setStyleSheet("color: #9ccc65; font-family: Consolas;")
        raw.addWidget(self.raw_label)
        raw.addStretch(1)
        root.addLayout(raw)

        # ---- 配置 ----
        self._build_config_area(root)

    def _build_config_area(self, root: QVBoxLayout):
        grid = QGridLayout()
        grid.setSpacing(8)
        grid.addWidget(QLabel("方向盘→轴:"), 0, 0)
        self.steer_combo = QComboBox()
        self.steer_combo.addItems(VJOY_AXIS_NAMES)
        grid.addWidget(self.steer_combo, 0, 1)

        grid.addWidget(QLabel("油门→轴:"), 0, 2)
        self.throttle_combo = QComboBox()
        self.throttle_combo.addItems(VJOY_AXIS_NAMES)
        grid.addWidget(self.throttle_combo, 0, 3)

        grid.addWidget(QLabel("刹车→轴:"), 0, 4)
        self.brake_combo = QComboBox()
        self.brake_combo.addItems(VJOY_AXIS_NAMES)
        grid.addWidget(self.brake_combo, 0, 5)

        grid.addWidget(QLabel("vJoy 设备号:"), 1, 0)
        self.device_spin = QSpinBox()
        self.device_spin.setRange(1, 16)
        grid.addWidget(self.device_spin, 1, 1)

        grid.addWidget(QLabel("目标 MAC（留空自动扫描）:"), 1, 2)
        self.address_edit = QLineEdit()
        self.address_edit.setPlaceholderText("例如 3C:5A:B4:XX:XX:XX")
        grid.addWidget(self.address_edit, 1, 3, 1, 2)

        self.save_btn = QPushButton("保存配置")
        self.save_btn.clicked.connect(self.save_config)
        grid.addWidget(self.save_btn, 1, 5)

        # 加载当前配置
        am = self.cfg.get("axis_map", {})
        self.steer_combo.setCurrentText(am.get("steer", "X"))
        self.throttle_combo.setCurrentText(am.get("throttle", "Y"))
        self.brake_combo.setCurrentText(am.get("brake", "RZ"))
        self.device_spin.setValue(int(self.cfg.get("vjoy_device_id", 1)))
        self.address_edit.setText(self.cfg.get("target_address", ""))
        root.addLayout(grid)

    def set_status(self, text: str):
        self.status_label.setText("● " + text)

    def set_transport(self, use_wire: bool):
        """切换传输方式标签：True=有线（USB），False=蓝牙（BLE）。"""
        if use_wire:
            self.transport_label.setText("有线")
            self.transport_label.setStyleSheet(
                "color: #4caf50; border: 1px solid #4caf50; border-radius: 8px;"
                "padding: 2px 10px; font-weight: bold;"
            )
        else:
            self.transport_label.setText("蓝牙")
            self.transport_label.setStyleSheet(
                "color: #64b5f6; border: 1px solid #64b5f6; border-radius: 8px;"
                "padding: 2px 10px; font-weight: bold;"
            )

    def set_stall(self, active: bool):
        self.stall_label.setText("⚠ 数据断流，vJoy 已回中" if active else "")

    def set_vjoy_status(self, ok: bool, err: str = ""):
        if ok:
            self.vjoy_label.setText(f"vJoy: 设备 {self.cfg.get('vjoy_device_id', 1)} 正常")
            self.vjoy_label.setStyleSheet("color: #4caf50;")
        else:
            self.vjoy_label.setText(f"vJoy: 异常 - {err}")
            self.vjoy_label.setStyleSheet("color: #f44336;")

    def update_data(self, steer: float, throttle: float, brake: float):
        self.gauge.set_steer(steer)
        self.throttle_bar.set_value(throttle)
        self.brake_bar.set_value(brake)
        self.raw_label.setText(
            f"steer={steer:+.2f}  throttle={throttle:.2f}  brake={brake:.2f}"
        )

    def save_config(self):
        self.cfg["axis_map"] = {
            "steer": self.steer_combo.currentText(),
            "throttle": self.throttle_combo.currentText(),
            "brake": self.brake_combo.currentText(),
        }
        self.cfg["vjoy_device_id"] = self.device_spin.value()
        self.cfg["target_address"] = self.address_edit.text().strip()
        try:
            with open(app_path("config.json"), "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            self.status_label.setText("● 配置已保存")
        except OSError as e:
            self.status_label.setText(f"● 保存失败: {e}")
