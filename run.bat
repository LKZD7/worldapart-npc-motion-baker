@echo off
chcp 65001 >nul
title 不问凡尘·视频分段生成工具
echo ======================================
echo       模式选择
echo ======================================
echo 1 = 旧模式：4段视频处理 (proc.py，读取v1.mp4 v2.mp4 v3.mp4 v4.mp4)
echo 2 = 新模式：单个视频首尾加静帧 (proc_single.py，支持mp4/mov/mkv/avi/webm等)
echo.
set /p mode=请输入模式编号[1/2]: 

if "%mode%"=="1" goto mode_old
if "%mode%"=="2" goto mode_single

echo 输入无效，请输入1或者2！
pause
exit /b 1

:mode_old
echo.
echo ----------旧4视频模式----------
set /p space_id=请输入5位SpaceID(例:15011): 
set /p npc_id=请输入6位NpcID(例:150101): 
if "%space_id%"=="" (
    echo 错误：SpaceID不能为空！
    pause
    exit /b 1
)
if "%npc_id%"=="" (
    echo 错误：NpcID不能为空！
    pause
    exit /b 1
)
echo.
echo SpaceID=%space_id%
echo NpcID=%npc_id%
echo --------------------------------------
.\python-3.15.2-embed-win32\python proc.py %space_id% %npc_id%
goto finish

:mode_single
echo.
echo ----------单视频模式（首尾各1秒静帧+导出1536kbps wav）----------
echo 支持格式：mp4 mov mkv avi webm 等ffmpeg可读取的视频
echo 提示：可以直接把视频文件拖拽到此窗口自动填入完整路径
echo.
set /p video_path=请输入视频文件路径: 

if "%video_path%"=="" (
    echo 错误：视频路径不能为空！
    pause
    exit /b 1
)
:: 只校验文件是否存在，不校验后缀
if not exist "%video_path%" (
    echo 错误：找不到文件：%video_path%
    pause
    exit /b 1
)

set /p space_id=请输入5位SpaceID(例:15011): 
set /p npc_id=请输入6位NpcID(例:150101): 

if "%space_id%"=="" (
    echo 错误：SpaceID不能为空！
    pause
    exit /b 1
)
if "%npc_id%"=="" (
    echo 错误：NpcID不能为空！
    pause
    exit /b 1
)

echo.
echo SpaceID=%space_id%
echo NpcID=%npc_id%
echo 源视频: %video_path%
echo --------------------------------------
.\python-3.15.2-embed-win32\python proc_single.py %space_id% %npc_id% "%video_path%"
goto finish

:finish
echo.
echo 删除临时文件夹tmp_frames
rd /s /q tmp_frames 2>nul
echo ======================================
echo 脚本执行完成
echo ======================================
pause
