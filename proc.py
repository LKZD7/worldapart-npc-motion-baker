import json
import subprocess
import sys
import re
import math
import shutil
from pathlib import Path

# =====================配置参数=====================
INPUT_VIDEO_PATHS = [
    "./v1.mp4",
    "./v2.mp4",
    "./v3.mp4",
    "./v4.mp4",
]
BASE_OUT_ROOT = Path("./output/spaces")
TMP_DIR = Path("./tmp_frames")
TMP_DIR.mkdir(exist_ok=True)
EXTEND_SEC = 0.5


def parse_ffmpeg_time_str(timestr: str) -> float:
    h, m, s = timestr.split(":")
    return int(h)*3600 + int(m)*60 + float(s)


def run_ffmpeg_with_estimate(cmd: list, total_duration_sec: float = None):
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
    ret = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if ret.returncode != 0:
        print("❌ffmpeg错误：")
        print(ret.stderr)
        raise RuntimeError(f"ffmpeg返回码={ret.returncode}")


def get_video_duration(video_path: Path) -> float:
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


# ========== 工具函数 ffprobe读取视频元信息【兼容MKV】================
def get_video_meta(video_path):
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_streams",
        "-show_format",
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
    if fps_den == 0:
        raise RuntimeError("视频解析失败，fps分母为0，文件损坏")
    fps = fps_num / fps_den

    if "duration" in video_stream:
        duration = float(video_stream["duration"])
    else:
        duration = float(meta["format"]["duration"])
    if duration <= 0:
        raise RuntimeError("视频时长<=0，源视频损坏")

    if "nb_frames" in video_stream:
        total_frames = int(video_stream["nb_frames"])
    else:
        total_frames = int(round(duration * fps))
        print(f"⚠️警告：{video_path.name} 无nb_frames，使用时长*fps估算帧数 {total_frames}")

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
    if not Path(out_img).exists():
        raise RuntimeError(f"提取首帧失败，文件未生成：{out_img.resolve()}")


def extract_last_frame(vid_path, out_img, total_frames):
    """短视频改用帧号索引，不再使用‑sseof，增加输出文件校验"""
    last_idx = max(0, total_frames - 1)
    cmd = [
        "ffmpeg", "-y",
        "-i", str(vid_path),
        "-vf", f"select=eq(n\\,{last_idx})",
        "-frames:v", "1",
        str(out_img)
    ]
    run_ffmpeg_silent(cmd)
    if not Path(out_img).exists():
        raise RuntimeError(f"提取末帧失败，文件未生成：{out_img.resolve()}，last_idx={last_idx}")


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


def check_all_integer(output_json):
    assert isinstance(output_json["Timebase"], int)
    assert isinstance(output_json["TotalDurationPTS"], int)
    for seg in output_json["Segments"]:
        assert isinstance(seg["Timebase"], int)
        assert isinstance(seg["StartPTS"], int)
        assert isinstance(seg["EndPTS"], int)
        assert isinstance(seg["FrameCount"], int)
    print("✅校验通过：所有PTS、FrameCount均为整数，无小数点")


# 读取命令行参数： space_id(5位)  npc_id(6位)
if len(sys.argv) < 3:
    print("用法：python proc.py 5位SpaceID 6位NpcID")
    print("示例：python proc.py 15011 150101")
    sys.exit(1)

space_id = sys.argv[1]
npc_id = sys.argv[2]

# 严格校验
if not (space_id.isdigit() and len(space_id) == 5):
    raise ValueError(f"SpaceID必须是5位数字，收到：{space_id}")
if not (npc_id.isdigit() and len(npc_id) == 6):
    raise ValueError(f"NpcID必须是6位数字，收到：{npc_id}")

# =========动态输出目录 output/spaces/SpaceID/NpcID 自动创建+清空=========
OUTPUT_DIR = BASE_OUT_ROOT / space_id / npc_id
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
OUT_JSON_NAME = OUTPUT_DIR / "b1.mp4.segments.json"

print(f"✅使用 space_id={space_id}, npc_id={npc_id}")
print(f"✅前后扩展时长设置为：{EXTEND_SEC} 秒")
print(f"✅输出文件将保存至目录：{OUTPUT_DIR.resolve()}")


# ================主逻辑================
def main():
    segments = []
    concat_file_list = []
    base_meta = get_video_meta(Path(INPUT_VIDEO_PATHS[0]))
    base_w = base_meta["width"]
    base_h = base_meta["height"]
    base_fps_num = base_meta["fps_num"]
    base_fps_den = base_meta["fps_den"]
    base_fps = base_meta["fps"]

    # 向上取整得到近似整数帧率用于Timebase计算
    round_up_fps = math.ceil(base_fps)
    TIMEBASE = round_up_fps * 512

    current_start_pts = 0
    extend_frames = int(base_fps * EXTEND_SEC)

    print(f"扩展片段帧数：{extend_frames} 帧")
    print(f"原始帧率分数 {base_fps_num}/{base_fps_den} = {base_fps:.4f} fps")
    print(f"向上取整近似帧率: {round_up_fps} fps，Timebase = {round_up_fps} *512 = {TIMEBASE}")

    # 校验全部输入视频分辨率、帧率一致
    for vid_path in INPUT_VIDEO_PATHS:
        m = get_video_meta(Path(vid_path))
        if m["width"] != base_w or m["height"] != base_h:
            raise Exception(f"视频 {vid_path} 分辨率与基准不一致！要求四段视频分辨率相同")
        if abs(m["fps"] - base_fps) > 1e-6:
            raise Exception(f"视频 {vid_path} 帧率与基准不一致！要求四段视频帧率相同")

    vid_name = ['idle', 'special_idle_01', 'special_idle_02', 'idle_married']
    # 判断全部源视频是否都带音频；只要任意一个无音频，整体按无音频模式拼接
    any_no_audio = False
    for vp in INPUT_VIDEO_PATHS:
        if not has_audio_stream(Path(vp)):
            any_no_audio = True
            break
    src_has_audio = not any_no_audio
    if src_has_audio:
        print("\n🔊全部输入视频均包含音频流")
    else:
        print("\n🔇存在无音频输入视频，整体将仅拼接视频流")

    for idx, vid_path in enumerate(INPUT_VIDEO_PATHS):
        vid_path = Path(vid_path)
        meta = get_video_meta(vid_path)
        print(f"\n处理视频 {vid_path.name} |原始帧数:{meta['frames']} |源视频是否有音频:{meta['has_audio']}")
        first_img = TMP_DIR / f"{idx}_first.jpg"
        last_img = TMP_DIR / f"{idx}_last.jpg"
        extract_first_frame(vid_path, first_img)
        extract_last_frame(vid_path, last_img, meta["frames"])
        clip_first = TMP_DIR / f"{idx}_clip_first.mp4"
        clip_last = TMP_DIR / f"{idx}_clip_last.mp4"
        image_to_duration_video(first_img, clip_first, base_w, base_h, base_fps_num, base_fps_den, EXTEND_SEC)
        image_to_duration_video(last_img, clip_last, base_w, base_h, base_fps_num, base_fps_den, EXTEND_SEC)

        concat_file_list.append(str(clip_first.resolve()))
        concat_file_list.append(str(vid_path.resolve()))
        concat_file_list.append(str(clip_last.resolve()))

        dur_orig_pts = meta["duration"] * TIMEBASE
        current_start_pts = int(current_start_pts + EXTEND_SEC * TIMEBASE)
        seg = {
            "VPath": f"spaces/{space_id}/npc_{npc_id}:{vid_name[idx]}",
            "SourceIdentifier": f"spaces/{space_id}/npc_{npc_id}:{vid_name[idx]}",
            "FrameCount": int(meta["frames"] + 2 * base_fps),
            "Timebase": TIMEBASE,
            "StartPTS": current_start_pts,
            "EndPTS": int(current_start_pts + dur_orig_pts)
        }
        segments.append(seg)
        current_start_pts = int(seg["EndPTS"] + EXTEND_SEC * TIMEBASE)

    # ----------------filter_complex concat 拼接视频音频----------------
    ffmpeg_args = ["ffmpeg", "-y"]
    for file_path in concat_file_list:
        ffmpeg_args.extend(["-i", str(file_path)])
    n_seg = len(concat_file_list)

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

    print("\n开始ffmpeg filter_complex拼接输出 b1.mp4 ...")
    total_all_dur = sum(get_video_duration(Path(p)) for p in INPUT_VIDEO_PATHS) + EXTEND_SEC * 2 * 4
    run_ffmpeg_with_estimate(ffmpeg_args, total_duration_sec=total_all_dur)

    # ----------------输出segments json----------------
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
    check_all_integer(output_json)
    out_file = Path(OUT_JSON_NAME)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(output_json, f, ensure_ascii=False, indent=2)

    print(f"\n输出视频：{Path(OUT_VIDEO_NAME).resolve()}")
    print(f"输出json：{out_file.resolve()}")
    print(f"Timebase={TIMEBASE}，总PTS时长 {current_start_pts}，总秒数 {current_start_pts / TIMEBASE:.3f}s")
    print("\n=====校验各段PTS与帧数匹配=====")
    for seg in segments:
        delta = seg["EndPTS"] - seg["StartPTS"]
        ok = delta == seg["FrameCount"] * 512
        print(f"{seg['VPath']} |FrameCount={seg['FrameCount']} |pts_delta={delta} |match:{ok}")


if __name__ == "__main__":
    main()
