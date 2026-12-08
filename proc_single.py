import json
import subprocess
import sys
from pathlib import Path

# =====================配置参数=====================
OUTPUT_DIR = Path("./output")
OUTPUT_DIR.mkdir(exist_ok=True)
OUT_VIDEO_NAME = OUTPUT_DIR / "b1.mp4"
OUT_AUDIO_WAV = OUTPUT_DIR / "idle.wav"
OUT_JSON_NAME = OUTPUT_DIR / "b1.mp4.segments.json"
TMP_DIR = Path("./tmp_frames")
TMP_DIR.mkdir(exist_ok=True)

EXTEND_SEC = 1.0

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

# =========自动预处理：消除displaymatrix旋转矩阵，输出像素旋转完成的临时视频========
FIXED_INPUT = TMP_DIR / "_fixed_src.mp4"
print("\n🔧预处理视频：烧录画面旋转元数据，消除displaymatrix旋转标签...")
cmd_fix = [
    "ffmpeg", "-y",
    "-autorotate", "1",
    "-i", str(RAW_INPUT_VIDEO),
    "-c:v", "libx264",
    "-preset", "fast",
    "-crf", "18",
    "-c:a", "aac",
    "-b:a", "192k",
    str(FIXED_INPUT)
]
ret_fix = subprocess.run(cmd_fix, capture_output=True)
if ret_fix.returncode != 0:
    print("❌预处理视频失败")
    print(ret_fix.stderr.decode("utf‑8", errors="replace"))
    raise RuntimeError("视频预处理失败")

INPUT_VIDEO = FIXED_INPUT  # 后续全部逻辑使用预处理后的视频
print(f"✅预处理完成，使用处理后视频：{INPUT_VIDEO.resolve()}")

# ================工具函数 ffprobe读取视频元信息================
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
    subprocess.run(cmd, capture_output=True)

def extract_last_frame(vid_path, out_img, total_frames):
    target_n = total_frames - 1
    cmd = [
        "ffmpeg", "-y",
        "-i", str(vid_path),
        "-vf", f"select=eq(n\\,{target_n})",
        "-frames:v", "1",
        str(out_img)
    ]
    subprocess.run(cmd, capture_output=True)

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
    ret = subprocess.run(cmd, capture_output=True)
    if ret.returncode != 0:
        print(f"⚠️生成静帧片段失败 {out_clip}")
        print(ret.stderr.decode("utf‑8", errors="replace"))

def export_wav_1536kbps(src_video, out_wav):
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src_video),
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "48000",
        "-ac", "2",
        str(out_wav)
    ]
    ret = subprocess.run(cmd, capture_output=True)
    if ret.returncode !=0:
        print("⚠️导出wav音频失败")
        print(ret.stderr.decode("utf‑8", errors="replace"))
        raise RuntimeError("wav导出失败")

def check_all_integer(output_json):
    assert isinstance(output_json["Timebase"], int)
    assert isinstance(output_json["TotalDurationPTS"], int)
    for seg in output_json["Segments"]:
        assert isinstance(seg["Timebase"], int)
        assert isinstance(seg["StartPTS"], int)
        assert isinstance(seg["EndPTS"], int)
        assert isinstance(seg["FrameCount"], int)
    print("✅校验通过：所有PTS、FrameCount均为整数，无小数点")

# ================主逻辑================
def main():
    segments = []
    concat_file_list = []

    meta = get_video_meta(INPUT_VIDEO)
    base_w = meta["width"]
    base_h = meta["height"]
    base_fps_num = meta["fps_num"]
    base_fps_den = meta["fps_den"]
    base_fps = meta["fps"]

    TIMEBASE = base_fps_num * 512
    current_start_pts = 0

    extend_frames = int(base_fps * EXTEND_SEC)
    print(f"扩展片段帧数：{extend_frames} 帧")
    print(f"基准参数：width={base_w}, height={base_h}, fps={base_fps_num}/{base_fps_den}")
    print(f"计算得到 Timebase = {base_fps_num} *512 = {TIMEBASE}")

    print("\n🔊导出1536kbps wav音频 (pcm_s16le 48k stereo)...")
    export_wav_1536kbps(RAW_INPUT_VIDEO, OUT_AUDIO_WAV) # wav从原始视频提取，避免二次转码音质损耗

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

    current_start_pts = current_start_pts + EXTEND_SEC * TIMEBASE

    seg = {
        "VPath": f"spaces/{space_id}/npc_{npc_id}:idle",
        "SourceIdentifier": f"spaces/{space_id}/npc_{npc_id}:idle",
        "FrameCount": int(framecnt_orig + 2 * base_fps),
        "Timebase": TIMEBASE,
        "StartPTS": current_start_pts,
        "EndPTS": int(current_start_pts + dur_orig_pts),
        "Audio": "idle.wav"
    }
    segments.append(seg)
    current_start_pts = seg["EndPTS"] + EXTEND_SEC * TIMEBASE

    ffmpeg_args = ["ffmpeg", "-y"]
    for file_path in concat_file_list:
        ffmpeg_args.extend(["-i", str(file_path)])
    n_seg = len(concat_file_list)
    filter_parts = []
    for i in range(n_seg):
        filter_parts.append(f"[{i}:v][{i}:a]")
    filter_str = "".join(filter_parts) + f"concat=n={n_seg}:v=1:a=1[vout][aout]"
    ffmpeg_args.extend([
        "-filter_complex", filter_str,
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "18",
        "-c:a", "aac",
        "-b:a", "192k",
        str(OUT_VIDEO_NAME)
    ])
    print("\n开始ffmpeg filter_complex拼接输出 b1.mp4 (首尾各1秒静帧) ...")
    ret = subprocess.run(ffmpeg_args, capture_output=True)
    if ret.returncode != 0:
        print("❌ffmpeg拼接错误 stderr:")
        print(ret.stderr.decode("utf‑8", errors="replace"))
        raise RuntimeError("ffmpeg拼接失败")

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
    out_file = Path(OUT_JSON_NAME)
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(output_json, f, ensure_ascii=False, indent=2)

    print(f"\n输出拼接视频：{Path(OUT_VIDEO_NAME).resolve()}")
    print(f"输出wav音频：{OUT_AUDIO_WAV.resolve()}")
    print(f"输出json：{out_file.resolve()}")
    print(f"Timebase={TIMEBASE}，总PTS时长 {current_start_pts}，总秒数 {current_start_pts / TIMEBASE:.3f}s")

    print("\n=====校验各段PTS与帧数匹配=====")
    for seg in segments:
        delta = seg["EndPTS"] - seg["StartPTS"]
        ok = delta == seg["FrameCount"] * 512
        print(f"{seg['VPath']} |FrameCount={seg['FrameCount']} |pts_delta={delta} |match:{ok}")

if __name__ == "__main__":
    main()
