@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo  DriveController 电脑端打包脚本
echo ============================================

echo [1/3] 安装 PyInstaller...
python -m pip install pyinstaller --quiet --disable-pip-version-check
if errorlevel 1 goto :err

echo [2/3] PyInstaller 打包（onedir，无控制台窗口）...
python -m PyInstaller --noconfirm --clean --noconsole --onedir --name DriveController ^
  --collect-all bleak --collect-all winsdk ^
  main.py
if errorlevel 1 goto :err

echo [3/3] 复制 adb 与配置文件到发布目录...
copy /Y adb.exe "dist\DriveController\" >nul
copy /Y AdbWinApi.dll "dist\DriveController\" >nul
copy /Y AdbWinUsbApi.dll "dist\DriveController\" >nul
copy /Y config.json "dist\DriveController\" >nul

echo.
echo 打包完成！
echo 发布目录：%~dp0dist\DriveController\
echo 启动方式：双击 DriveController.exe（config.json 可编辑，日志见 run.log）
echo.
pause
exit /b 0

:err
echo.
echo 打包失败！请检查上方报错信息。
pause
exit /b 1
