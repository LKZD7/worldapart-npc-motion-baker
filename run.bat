@echo off
setlocal enabledelayedexpansion
title 不问凡尘·视频分段生成工具

:menu
cls
echo ======================================
echo       模式选择
echo ======================================
echo 0 = 退出程序
echo 1 = 旧模式：4段视频处理 (proc.py，读取v1.mp4 v2.mp4 v3.mp4 v4.mp4)
echo 2 = 新模式：单个视频首尾加静帧 (proc_single.py，支持mp4/mov/mkv/avi/webm等)
echo.
set /p mode=请输入模式编号[0/1/2]: 

if "!mode!"=="0" goto exit_app
if "!mode!"=="1" goto mode_old
if "!mode!"=="2" goto mode_single
echo 输入无效，请输入0、1或者2！
pause
goto menu

:mode_old
echo.
echo ----------旧4视频模式----------
set /p space_id=请输入5位SpaceID(例:15011): 
set /p npc_id=请输入6位NpcID(例:150101): 
if "!space_id!"=="" (
    echo 错误：SpaceID不能为空！
    pause
    goto menu
)
if "!npc_id!"=="" (
    echo 错误：NpcID不能为空！
    pause
    goto menu
)
echo.
echo SpaceID=!space_id!
echo NpcID=!npc_id!
echo --------------------------------------
.\python-3.15.2-embed-win32\python proc.py !space_id! !npc_id!
goto finish

:mode_single
echo.
echo ----------单视频模式（首尾各1秒静帧+导出1536kbps wav）----------
echo 支持格式：mp4 mov mkv avi webm 等ffmpeg可读取的视频
echo 提示：可以直接把视频文件拖拽到此窗口自动填入完整路径
echo.
set "video_path="
set /p video_path=请输入视频文件路径: 
:: 移除变量里面所有双引号，解决拖拽自带引号问题
set "video_path=!video_path:"=!"
if "!video_path!"=="" (
    echo 错误：视频路径不能为空！
    pause
    goto menu
)
if not exist "!video_path!" (
    echo 错误：找不到文件：!video_path!
    pause
    goto menu
)
set /p space_id=请输入5位SpaceID(例:15011): 
set /p npc_id=请输入6位NpcID(例:150101): 
if "!space_id!"=="" (
    echo 错误：SpaceID不能为空！
    pause
    goto menu
)
if "!npc_id!"=="" (
    echo 错误：NpcID不能为空！
    pause
    goto menu
)
echo.
echo SpaceID=!space_id!
echo NpcID=!npc_id!
echo 源视频: !video_path!
echo --------------------------------------
.\python-3.15.2-embed-win32\python proc_single.py !space_id! !npc_id! "!video_path!"
goto finish

:finish
echo.
echo 删除临时文件夹tmp_frames
rd /s /q tmp_frames 2>nul
echo ======================================
echo       本轮处理完成，按任意键返回菜单
echo ======================================
pause >nul
goto menu

:exit_app
echo 正在退出程序...
endlocal
exit /b 0
