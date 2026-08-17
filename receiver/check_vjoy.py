"""临时脚本：读取 vJoy 设备 1 的轴值，验证数据流是否写入。"""
import ctypes

dll = ctypes.WinDLL(r"C:\Program Files\vJoy\x64\vJoyInterface.dll")
get = dll.GetVJDAxisValue
get.restype = ctypes.c_long
get.argtypes = [ctypes.c_uint, ctypes.c_uint]

AXES = {"X": 0x30, "Y": 0x31, "Z": 0x32, "RX": 0x33, "RY": 0x34, "RZ": 0x35}
for name, code in AXES.items():
    v = get(code, 1)
    print(f"{name}: {v}  ({v / 32767:.3f})")
