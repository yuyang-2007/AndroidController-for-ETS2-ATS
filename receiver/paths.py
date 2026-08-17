"""程序路径工具：保证程序无论以源码运行还是打包成 exe，所有文件
（配置、日志、adb 等）都定位到「程序所在目录」，可随意移动、可分发。"""
import os
import sys


def base_dir() -> str:
    """程序根目录：打包后为 exe 所在目录；源码运行为本文件所在目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def app_path(*parts: str) -> str:
    """拼接得到程序目录下的文件路径（相对路径的核心实现）。"""
    return os.path.join(base_dir(), *parts)
