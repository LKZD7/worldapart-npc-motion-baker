import json
import subprocess
import sys
import re
import math
from pathlib import Path
import shutil
# =====================配置参数=====================
# 基础根输出目录，子目录由space_id/npc_id动态生成
BASE_OUT_ROOT = Path("./output/spaces")
TMP_DIR = Path("./tmp_frames")
TMP_DIR.mkdir(exist_ok=True)
EXTEND_SEC = 1.0


def parse_ffmpeg_time_str(timestr: str) -> float:
    """ffmpeg time=00:01:23.45 → 返回总秒数"""
    h, m, s = timestr.split(":")
    return int(h)*3600 + int(m)*60 + float(s)


def run_ffmpeg_with_estimate(cmd: list, total_duration_sec: float = None):
    """
    执行ffmpeg，不输出刷屏日志；输出单行进度+预估剩余时间
    :param cmd: ffmpeg命令
    :param total_duration_sec: 源总时长(秒)，提供才能做剩余时间预估
    """
    p = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        bufsize=1
    )
    re_progress = re.compile(r"time=(\d{2}:\d{2}:\d{2}\.\d{2}).*speed=([0-9.]+)x")
    error_buf = []
    while True:
        line = p.stderr.readline()
        if not line and p.poll() is not None:
            break
        if not line:
            continue
        match = re_progress.search(line)
        if match and total_duration_sec is not None:
            time_str = match.group(1)
            speed = float(match.group(2))
            processed_sec = parse_ffmpeg_time_str(time_str)
            remain_sec = 0.0
            if speed > 0.001:
                remain_sec = (total_duration_sec - processed_sec) / speed
            print(f"\r⏳进度：{processed_sec:.1f}/{total_duration_sec:.1f}s | 倍速x{speed:.2f} | 预估剩余 {remain_sec:.0f}s     ", end="", flush=True)
        else:
            error_buf.append(line)
    retcode = p.wait()
    print("")
    if retcode != 0:
        err_text = "".join(error_buf)
        print("❌ffmpeg执行错误：")
        print(err_text)
        raise RuntimeError(f"ffmpeg返回码={retcode}")


def run_ffmpeg_silent(cmd):
    """短任务（截图、生成小静帧）完全静默输出，无进度打印"""
    ret = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if ret.returncode != 0:
        print("❌ffmpeg错误：")
        print(ret.stderr)
        raise RuntimeError(f"ffmpeg返回码={ret.returncode}")


def get_video_duration(video_path: Path) -> float:
    """只获取视频总时长，用于预估剩余时间"""
    cmd = [
        "ffprobe", "-v", "error",
        "-print_format", "json",
        "-show_format",
        str(video_path)
    ]
    out = subprocess.check_output(cmd, encoding="utf8")
    meta = json.loads(out)
    return float(meta["format"]["duration"])


def has_audio_stream(video_path: Path) -> bool:
    """检测视频是否含有音频流"""
    cmd = [
        "ffprobe", "-v", "error",
        "-print_format", "json",
        "-show_streams",
        str(video_path)
    ]
    out = subprocess.check_output(cmd, encoding="utf-8", errors="replace")
    meta = json.loads(out)
    audio_list = [s for s in meta["streams"] if s["codec_type"] == "audio"]
    return len(audio_list) > 0


def has_rotation_metadata(video_path: Path) -> bool:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_streams",
        str(video_path)
    ]
    result = subprocess.run(
        cmd,
        capture_output=True,
        encoding="utf-8",
        errors="replace"
    )
    text = result.stdout + result.stderr
    if "displaymatrix" in text or "rotation" in text:
        return True
    return False


if len(sys.argv) < 4:
    print("用法：python proc_single.py 5位SpaceID 6位NpcID input_video.mp4")
    print("示例：python proc_single.py 15011 150101 ./test.mp4")
    sys.exit(1)

space_id = sys.argv[1]
npc_id = sys.argv[2]
RAW_INPUT_VIDEO = Path(sys.argv[3])

if not (space_id.isdigit() and len(space_id) == 5):
    raise ValueError(f"SpaceID必须是5位数字，收到：{space_id}")
if not (npc_id.isdigit() and len(npc_id) == 6):
    raise ValueError(f"NpcID必须是6位数字，收到：{npc_id}")
if not RAW_INPUT_VIDEO.exists():
    raise FileNotFoundError(f"输入视频不存在：{RAW_INPUT_VIDEO.resolve()}")

print(f"✅使用 space_id={space_id}, npc_id={npc_id}")
print(f"✅原始输入视频：{RAW_INPUT_VIDEO.resolve()}")
print(f"✅前后扩展时长设置为：{EXTEND_SEC} 秒")

# =========动态构造输出目录 spaces/SpaceID/NpcID =========
OUTPUT_DIR = BASE_OUT_ROOT / space_id / npc_id
# 目录存在并且不为空 → 清空目录
if OUTPUT_DIR.exists():
    if any(OUTPUT_DIR.iterdir()):
        print(f"\n🗑️输出目录不为空，清空旧内容：{OUTPUT_DIR.resolve()}")
        for item in OUTPUT_DIR.iterdir():
            if item.is_file():
                item.unlink()
            elif item.is_dir():
                shutil.rmtree(item)
else:
    print(f"\n📂创建输出目录：{OUTPUT_DIR.resolve()}")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUT_VIDEO_NAME = OUTPUT_DIR / "b1.mp4"
OUT_AUDIO_WAV = OUTPUT_DIR / "idle.wav"
OUT_JSON_NAME = OUTPUT_DIR / "b1.mp4.segments.json"

# 获取源视频总时长，用于转码预估时间
src_total_dur = get_video_duration(RAW_INPUT_VIDEO)
src_has_audio = has_audio_stream(RAW_INPUT_VIDEO)

# =====================新增逻辑：统一得到标准MP4，后续走原版流程=====================
NORMALIZED_MP4 = TMP_DIR / "tmp_normalized.mp4"
need_convert = False

suffix = RAW_INPUT_VIDEO.suffix.lower()
if suffix != ".mp4":
    print(f"\n🔍输入不是MP4({suffix})，将先转码为标准临时MP4")
    need_convert = True
else:
    if has_rotation_metadata(RAW_INPUT_VIDEO):
        print("\n🔍MP4检测到旋转元数据，需要转码烧录旋转")
        need_convert = True

if need_convert:
    cmd_norm = [
        "ffmpeg", "-y",
        "-autorotate", "1",
        "-i", str(RAW_INPUT_VIDEO),
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "18",
    ]
    if src_has_audio:
        cmd_norm.extend(["-c:a", "aac", "-b:a", "192k"])
    cmd_norm.append(str(NORMALIZED_MP4))
    run_ffmpeg_with_estimate(cmd_norm, total_duration_sec=src_total_dur)
    INPUT_VIDEO = NORMALIZED_MP4
    print(f"✅归一化完成，标准MP4临时文件：{INPUT_VIDEO.resolve()}")
else:
    print("\n🔍已是标准MP4，无需转码，直接使用源文件")
    INPUT_VIDEO = RAW_INPUT_VIDEO

# ================【下面全部是你原来的原版代码】================
def get_video_meta(video_path):
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_streams",
        str(video_path)
    ]
    out = subprocess.check_output(cmd, encoding="utf8")
    meta = json.loads(out)
    video_stream = [s for s in meta["streams"] if s["codec_type"] == "video"][0]
    audio_streams = [s for s in meta["streams"] if s["codec_type"] == "audio"]
    width = int(video_stream["width"])
    height = int(video_stream["height"])
    fps_frac = video_stream["avg_frame_rate"].split("/")
    fps_num = int(fps_frac[0])
    fps_den = int(fps_frac[1])
    fps = fps_num / fps_den
    duration = float(video_stream["duration"])
    total_frames = int(video_stream["nb_frames"])
    has_audio = len(audio_streams) > 0
    return {
        "width": width,
        "height": height,
        "fps": fps,
        "fps_num": fps_num,
        "fps_den": fps_den,
        "duration": duration,
        "frames": total_frames,
        "has_audio": has_audio
    }


def extract_first_frame(vid_path, out_img):
    cmd = [
        "ffmpeg", "-y",
        "-i", str(vid_path),
        "-vf", "select=eq(n\\,0)",
        "-frames:v", "1",
        str(out_img)
    ]
    run_ffmpeg_silent(cmd)


def extract_last_frame(vid_path, out_img, total_frames):
    target_n = total_frames - 1
    cmd = [
        "ffmpeg", "-y",
        "-i", str(vid_path),
        "-vf", f"select=eq(n\\,{target_n})",
        "-frames:v", "1",
        str(out_img)
    ]
    run_ffmpeg_silent(cmd)


def image_to_duration_video(img_path, out_clip, width, height, fps_num, fps_den, duration_sec):
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(img_path),
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t", str(duration_sec),
        "-vf", f"scale=w={width}:h={height},setsar=1",
        "-r", f"{fps_num}/{fps_den}",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-map", "0:v",
        "-map", "1:a",
        str(out_clip)
    ]
    run_ffmpeg_silent(cmd)


def export_wav_1536kbps(src_video, out_wav) -> bool:
    """
    有音频：输出wav返回True；无音频：不生成文件，返回False
    """
    if has_audio_stream(src_video):
        print("🔊检测到音频流，从源文件提取wav")
        cmd = [
            "ffmpeg", "-y",
            "-i", str(src_video),
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", "48000",
            "-ac", "2",
            str(out_wav)
        ]
        run_ffmpeg_silent(cmd)
        return True
    else:
        print("🔇源文件无音频流，跳过wav输出")
        return False


def check_all_integer(output_json):
    assert isinstance(output_json["Timebase"], int)
    assert isinstance(output_json["TotalDurationPTS"], int)
    for seg in output_json["Segments"]:
        assert isinstance(seg["Timebase"], int)
        assert isinstance(seg["StartPTS"], int)
        assert isinstance(seg["EndPTS"], int)
        assert isinstance(seg["FrameCount"], int)
    print("✅校验通过：所有PTS、FrameCount均为整数，无小数点")


def main():
    segments = []
    concat_file_list = []
    meta = get_video_meta(INPUT_VIDEO)
    base_w = meta["width"]
    base_h = meta["height"]
    base_fps_num = meta["fps_num"]
    base_fps_den = meta["fps_den"]
    base_fps = meta["fps"]

    # 向上取整得到近似整数帧率用于Timebase计算
    round_up_fps = math.ceil(base_fps)
    TIMEBASE = round_up_fps * 512

    current_start_pts = 0
    extend_frames = int(base_fps * EXTEND_SEC)
    print(f"扩展片段帧数：{extend_frames} 帧")
    print(f"原始帧率分数 {base_fps_num}/{base_fps_den} = {base_fps:.4f} fps")
    print(f"向上取整近似帧率: {round_up_fps} fps，Timebase = {round_up_fps} *512 = {TIMEBASE}")

    print("\n准备wav音频文件...")
    audio_exists = export_wav_1536kbps(RAW_INPUT_VIDEO, OUT_AUDIO_WAV)
    audio_field_value = "idle.wav" if audio_exists else ""

    first_img = TMP_DIR / f"single_first.jpg"
    last_img = TMP_DIR / f"single_last.jpg"
    extract_first_frame(INPUT_VIDEO, first_img)
    extract_last_frame(INPUT_VIDEO, last_img, meta["frames"])

    clip_first = TMP_DIR / f"clip_begin_1s.mp4"
    clip_last = TMP_DIR / f"clip_end_1s.mp4"
    image_to_duration_video(first_img, clip_first, base_w, base_h, base_fps_num, base_fps_den, EXTEND_SEC)
    image_to_duration_video(last_img, clip_last, base_w, base_h, base_fps_num, base_fps_den, EXTEND_SEC)

    concat_file_list.append(str(clip_first.resolve()))
    concat_file_list.append(str(INPUT_VIDEO.resolve()))
    concat_file_list.append(str(clip_last.resolve()))

    framecnt_orig = meta["frames"]
    dur_orig_pts = framecnt_orig / base_fps * TIMEBASE
    current_start_pts = int(current_start_pts + EXTEND_SEC * TIMEBASE)
    seg = {
        "VPath": f"spaces/{space_id}/npc_{npc_id}:idle",
        "SourceIdentifier": f"spaces/{space_id}/npc_{npc_id}:idle",
        "FrameCount": int(framecnt_orig + 2 * base_fps),
        "Timebase": TIMEBASE,
        "StartPTS": current_start_pts,
        "EndPTS": int(current_start_pts + dur_orig_pts),
        "Audio": audio_field_value
    }
    segments.append(seg)
    current_start_pts = int(seg["EndPTS"] + EXTEND_SEC * TIMEBASE)

    ffmpeg_args = ["ffmpeg", "-y"]
    for file_path in concat_file_list:
        ffmpeg_args.extend(["-i", str(file_path)])
    n_seg = len(concat_file_list)
    # =========关键修复：动态生成filter_complex=========
    if src_has_audio:
        filter_parts = []
        for i in range(n_seg):
            filter_parts.append(f"[{i}:v][{i}:a]")
        filter_str = "".join(filter_parts) + f"concat=n={n_seg}:v=1:a=1[vout][aout]"
        ffmpeg_args.extend([
            "-filter_complex", filter_str,
            "-map", "[vout]",
            "-map", "[aout]",
        ])
    else:
        # 源无音频：只取视频流，concat a=0，不处理音频
        filter_parts = []
        for i in range(n_seg):
            filter_parts.append(f"[{i}:v]")
        filter_str = "".join(filter_parts) + f"concat=n={n_seg}:v=1:a=0[vout]"
        ffmpeg_args.extend([
            "-filter_complex", filter_str,
            "-map", "[vout]",
        ])

    ffmpeg_args.extend([
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "18",
    ])
    if src_has_audio:
        ffmpeg_args.extend(["-c:a", "aac", "-b:a", "192k"])
    ffmpeg_args.append(str(OUT_VIDEO_NAME))

    print("\n开始ffmpeg filter_complex拼接输出 b1.mp4 (首尾各1秒静帧) ...")
    concat_total = meta["duration"] + EXTEND_SEC * 2
    run_ffmpeg_with_estimate(ffmpeg_args, total_duration_sec=concat_total)

    output_json = {
        "Version": "v12",
        "EncodingProfile": "p3",
        "Timebase": TIMEBASE,
        "Parameters": {
            "Width": base_w,
            "Height": base_h,
            "FrameRate": f"{base_fps_num}/{base_fps_den}",
            "CodecName": "h264",
            "TimeBase": f"1/{TIMEBASE}"
        },
        "Segments": segments,
        "TotalDurationPTS": current_start_pts
    }
    out_file = OUT_JSON_NAME
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(output_json, f, ensure_ascii=False, indent=2)

    print(f"\n输出拼接视频：{Path(OUT_VIDEO_NAME).resolve()}")
    if audio_exists:
        print(f"输出wav音频：{OUT_AUDIO_WAV.resolve()}")
    else:
        print("🔇无音频，跳过输出idle.wav")
    print(f"输出json：{out_file.resolve()}")
    print(f"Timebase={TIMEBASE}，总PTS时长 {current_start_pts}，总秒数 {current_start_pts / TIMEBASE:.3f}s")
    print("\n=====校验各段PTS与帧数匹配=====")
    for seg in segments:
        delta = seg["EndPTS"] - seg["StartPTS"]
        ok = delta == seg["FrameCount"] * 512
        print(f"{seg['VPath']} |FrameCount={seg['FrameCount']} |pts_delta={delta} |match:{ok}")


if __name__ == "__main__":
    main()
