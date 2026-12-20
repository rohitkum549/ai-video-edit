#!/usr/bin/env python3
"""Reusable TripStudio local JSON timeline renderer (Sample-Exact 48kHz PCM Audio Engine).

Fixes VFR drift, AAC priming accumulation, and FFmpeg amix/sidechaincompress
timestamp-drop bugs permanently:
  1. Each clip segment outputs video-only CFR MP4 (`-an`) and exact-duration
     48 kHz stereo PCM WAV (`pcm_s16le`) locked to the same input timestamps.
  2. Video segments concatenate with `-c copy` at locked 90000 timescale.
  3. All audio (speech, voice notes, music tracks, SFX) is mixed in pure
     float64 PCM at 48 kHz with exact sample indexing, smooth RMS envelope
     ducking under speech, and zero dropped frames.
  4. Two-pass EBU R128 loudnorm runs on the completed PCM master mix WAV.
  5. Final pass composites overlays + ASS captions (`fontsdir=assets/fonts`)
     and encodes AAC 48 kHz stereo ONCE from start_time=0.000000.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

STUDIO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_RATE = 48000

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".m2ts"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"}

GRADE_PRESETS: dict[str, str] = {
    "none": "",
    "warm_cinematic": (
        "eq=contrast=1.06:brightness=0.01:saturation=1.10:gamma=0.98,"
        "colorbalance=rs=0.04:gs=0.01:bs=-0.04:rh=0.03:bh=-0.03"
    ),
    "snax_travel": (
        "eq=contrast=1.08:brightness=0.015:saturation=1.12:gamma=0.99,"
        "colorbalance=rs=-0.01:gs=0.00:bs=0.02:rm=0.02:bm=-0.01:rh=0.04:gh=0.01:bh=-0.03"
    ),
    "sunset_gold": (
        "eq=contrast=1.07:brightness=0.01:saturation=1.16:gamma=0.98,"
        "colorbalance=rs=0.05:gs=0.02:bs=-0.04:rm=0.04:bm=-0.03:rh=0.06:gh=0.02:bh=-0.05"
    ),
    "night_lift": (
        "eq=contrast=1.05:brightness=0.04:saturation=1.08:gamma=1.18,"
        "colorbalance=rs=0.02:bs=0.02"
    ),
    "neutral_punch": "eq=contrast=1.08:saturation=1.08:gamma=1.0",
    "cool_moody": (
        "eq=contrast=1.07:brightness=-0.02:saturation=0.92,"
        "colorbalance=rs=-0.03:bs=0.05:rh=-0.02:bh=0.04"
    ),
    "film_fade": (
        "eq=contrast=0.95:brightness=0.02:saturation=0.92:gamma=1.05,"
        "curves=m='0/0.04 0.5/0.52 1/0.96'"
    ),
}


def find_binary(name: str) -> str:
    local = STUDIO_ROOT / "tools" / "bin" / name
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Required binary '{name}' not found in tools/bin or PATH.")


FFMPEG = find_binary("ffmpeg")
FFPROBE = find_binary("ffprobe")


def shlex_quote(s: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_./:=+-]+", s):
        return s
    return "'" + s.replace("'", "'\"'\"'") + "'"


def run_cmd(cmd: list[str], dry_run: bool = False, label: str = "") -> subprocess.CompletedProcess[str] | None:
    if label:
        print(f"[render] {label}")
    if dry_run:
        print("  CMD:", " ".join(shlex_quote(c) for c in cmd))
        return None
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        err = proc.stderr[-2500:] if proc.stderr else proc.stdout[-1500:]
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd[:6])} ...\n{err}")
    return proc


def ff_filter_path(path: Path | str) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def hex_to_ass_color(hex_color: str, alpha: str = "00") -> str:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        h = "FFE02D"
    return f"&H{alpha}{h[4:6]}{h[2:4]}{h[0:2]}&"


def probe_media(path: Path) -> dict[str, Any]:
    cmd = [
        FFPROBE, "-v", "error", "-protocol_whitelist", "file",
        "-show_entries",
        "format=duration,size,bit_rate,start_time:stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,sample_rate,channels,pix_fmt,start_time,duration,nb_frames,color_transfer,color_primaries:stream_side_data=rotation",
        "-of", "json", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {proc.stderr[:400]}")
    return json.loads(proc.stdout)


def get_duration(info: dict[str, Any]) -> float:
    dur = info.get("format", {}).get("duration")
    if dur is not None:
        return float(dur)
    for st in info.get("streams", []):
        if st.get("duration") is not None:
            return float(st["duration"])
    return 0.0


def is_hdr_stream(info: dict[str, Any]) -> bool:
    return any(
        st.get("codec_type") == "video" and st.get("color_transfer") in {"arib-std-b67", "smpte2084"}
        for st in info.get("streams", [])
    )


def has_audio_stream(info: dict[str, Any]) -> bool:
    return any(st.get("codec_type") == "audio" for st in info.get("streams", []))


def resolve_path(rel_or_abs: str, base_dir: Path) -> Path:
    p = Path(rel_or_abs)
    if p.is_absolute():
        if p.exists():
            return p
        raise FileNotFoundError(f"Absolute path not found: {p}")
    cand = (base_dir / p).resolve()
    if cand.exists():
        return cand
    root_cand = (STUDIO_ROOT / p).resolve()
    if root_cand.exists():
        return root_cand
    raise FileNotFoundError(f"Path '{rel_or_abs}' not found under '{base_dir}' or '{STUDIO_ROOT}'.")


def infer_base_dir(timeline_path: Path, explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    resolved = timeline_path.resolve()
    projects_dir = (STUDIO_ROOT / "projects").resolve()
    try:
        rel = resolved.relative_to(projects_dir)
        if rel.parts:
            return projects_dir / rel.parts[0]
    except ValueError:
        pass
    return STUDIO_ROOT


def build_grade_filter(grade: Any, base_dir: Path) -> str:
    if not grade or grade == "none":
        return ""
    if isinstance(grade, str):
        if grade not in GRADE_PRESETS:
            raise ValueError(f"Unknown color_grade preset '{grade}'. Available: {', '.join(GRADE_PRESETS)}")
        return GRADE_PRESETS[grade]
    if isinstance(grade, dict):
        parts: list[str] = []
        if grade.get("lut"):
            lut_path = resolve_path(grade["lut"], base_dir)
            parts.append(f"lut3d=file='{ff_filter_path(lut_path)}'")
        if isinstance(grade.get("eq"), dict):
            eq_opts = ":".join(f"{k}={v}" for k, v in grade["eq"].items())
            if eq_opts:
                parts.append(f"eq={eq_opts}")
        if grade.get("filter"):
            parts.append(str(grade["filter"]))
        return ",".join(parts)
    raise ValueError(f"Invalid color_grade value: {grade!r}")


def prepare_image_input(src: Path, tmp_dir: Path, idx: int) -> Path:
    ext = src.suffix.lower()
    if ext in {".heic", ".heif"}:
        from PIL import Image, ImageOps
        import pillow_heif
        pillow_heif.register_heif_opener()
        out = tmp_dir / f"img_{idx:03d}.png"
        with Image.open(src) as im:
            ImageOps.exif_transpose(im).convert("RGB").save(out, format="PNG")
        return out
    if ext in {".jpg", ".jpeg", ".webp"}:
        try:
            from PIL import Image, ImageOps
            with Image.open(src) as im:
                exif = im.getexif()
                if exif and exif.get(274, 1) != 1:
                    out = tmp_dir / f"img_{idx:03d}.png"
                    ImageOps.exif_transpose(im).save(out, format="PNG")
                    return out
        except Exception:
            pass
    return src


def prepare_overlay_input(src: Path, tmp_dir: Path, idx: int, target_w: int | None, target_h: int | None) -> tuple[Path, bool, bool]:
    ext = src.suffix.lower()
    if ext == ".svg":
        out = tmp_dir / f"ovl_{idx:03d}.png"
        if target_w and not target_h:
            try:
                m = re.search(r'viewBox=["\']\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)\s+([\d.]+)', src.read_text(encoding="utf-8", errors="ignore"))
                if m and float(m.group(1)) > 0:
                    target_h = max(1, int(round(target_w * float(m.group(2)) / float(m.group(1)))))
            except OSError:
                pass
        elif target_h and not target_w:
            try:
                m = re.search(r'viewBox=["\']\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)\s+([\d.]+)', src.read_text(encoding="utf-8", errors="ignore"))
                if m and float(m.group(2)) > 0:
                    target_w = max(1, int(round(target_h * float(m.group(1)) / float(m.group(2)))))
            except OSError:
                pass
        cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
        if target_w or target_h:
            cmd += ["-vf", f"scale={target_w or -1}:{target_h or -1}"]
        cmd += ["-frames:v", "1", str(out)]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to rasterize SVG overlay {src}: {proc.stderr[:500]}")
        return out, True, bool(target_w or target_h)
    if ext in IMAGE_EXTS:
        return prepare_image_input(src, tmp_dir, 900 + idx), True, False
    return src, False, False


def fmt_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def fmt_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    h, rem = divmod(cs_total, 3600_00)
    m, rem = divmod(rem, 60_00)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_highlight_text(text: str, highlight_hex: str) -> str:
    hl = hex_to_ass_color(highlight_hex)
    escaped = text.replace("{", "(").replace("}", ")").replace("\n", "\\N")
    return re.sub(r"\*([^*]+)\*", lambda m: f"{{\\c{hl}}}{m.group(1)}{{\\r}}", escaped)


def write_captions_from_items(
    items: list[dict[str, Any]],
    width: int,
    height: int,
    out_prefix: Path,
    fonts_cfg: dict[str, str] | None = None,
) -> tuple[Path, Path]:
    srt_path = out_prefix.with_suffix(".srt")
    ass_path = out_prefix.with_suffix(".ass")

    fc = fonts_cfg or {}
    font_dialog = fc.get("dialogue", "Poppins ExtraBold")
    font_title = fc.get("title", "Anton")
    font_joke = fc.get("joke", "Kalam")
    font_hindi = fc.get("hindi", "Mukta")
    font_meta = fc.get("meta", "DM Mono")
    font_quote = fc.get("quote", "Playfair Display")

    is_portrait = height > width
    base_fs = max(34, int(round(min(width, height) * (0.050 if is_portrait else 0.048))))
    outline = max(3, int(round(base_fs * 0.085)))
    margin_v = int(round(height * (0.16 if is_portrait else 0.075)))
    margin_lr = int(round(width * 0.07))
    meta_fs = max(24, int(round(min(width, height) * 0.028)))
    quote_fs = max(36, int(round(min(width, height) * 0.052)))
    title_fs = max(46, int(round(min(width, height) * 0.072)))

    srt_lines: list[str] = []
    for i, item in enumerate(items, start=1):
        if item.get("punchline"):
            plain = f"{item.get('setup', '')} {item['punchline']}".strip()
        else:
            plain = re.sub(r"\*([^*]+)\*", r"\1", str(item["text"]))
        srt_lines.append(f"{i}\n{fmt_srt_time(float(item['start']))} --> {fmt_srt_time(float(item['end']))}\n{plain}\n")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

    ass_header = f"""[Script Info]
Title: TripStudio Captions
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_dialog},{base_fs},&H00FFFFFF&,&H002DE0FF&,&H00121419&,&H80000000&,-1,0,0,0,100,100,0,0,1,{outline},3,2,{margin_lr},{margin_lr},{margin_v},1
Style: Punchline,{font_title},{int(round(base_fs * 1.48))},&H002DE0FF&,&H00FFFFFF&,&H00121419&,&H90000000&,0,0,0,0,100,100,1,0,1,{outline + 1},4,2,{margin_lr},{margin_lr},{margin_v},1
Style: Joke,{font_joke},{int(round(base_fs * 1.24))},&H002DE0FF&,&H00FFFFFF&,&H00121419&,&H90000000&,-1,0,0,0,100,100,0,0,1,{outline},3,2,{margin_lr},{margin_lr},{margin_v},1
Style: Hindi,{font_hindi},{int(round(base_fs * 1.08))},&H00FFFFFF&,&H002DE0FF&,&H00121419&,&H80000000&,-1,0,0,0,100,100,0,0,1,{outline},3,2,{margin_lr},{margin_lr},{margin_v},1
Style: Meta,{font_meta},{meta_fs},&H00FFFFFF&,&H002DE0FF&,&H000D0F14&,&HA80D0F14&,0,0,0,0,100,100,2,0,3,10,0,7,48,48,96,1
Style: MetaRight,{font_meta},{meta_fs},&H002DE0FF&,&H00FFFFFF&,&H000D0F14&,&HA80D0F14&,0,0,0,0,100,100,2,0,3,10,0,9,48,48,96,1
Style: Quote,{font_quote},{quote_fs},&H00FFFFFF&,&H002DE0FF&,&H00121419&,&H90000000&,-1,-1,0,0,100,100,0.5,0,1,{outline},4,5,{margin_lr},{margin_lr},0,1
Style: Tag,{font_dialog},{int(round(base_fs * 0.86))},&H00111318&,&H00111318&,&H002DE0FF&,&H002DE0FF&,-1,0,0,0,100,100,1,0,3,10,0,8,48,48,180,1
Style: TitleTop,{font_title},{title_fs},&H00FFFFFF&,&H002DE0FF&,&H00121419&,&H90000000&,0,0,0,0,100,100,2,0,1,{outline + 1},5,8,{margin_lr},{margin_lr},150,1
Style: Comic,{font_joke},{int(round(base_fs * 1.12))},&H00FFFFFF&,&H002DE0FF&,&H00121419&,&H90000000&,-1,0,0,0,100,100,0,0,1,{outline},3,8,{margin_lr},{margin_lr},210,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    for item in items:
        st_s = float(item["start"])
        en_s = float(item["end"])
        mv = int(item.get("margin_v", margin_v))
        if item.get("punchline"):
            setup = str(item.get("setup", "")).replace("{", "(").replace("}", ")")
            punch = str(item["punchline"]).replace("{", "(").replace("}", ")")
            p_style = str(item.get("punch_style", "Punchline"))
            delay = float(item.get("punch_delay", min(0.55, max(0.2, (en_s - st_s) * 0.28))))
            mid_s = min(en_s - 0.15, st_s + delay)
            if setup:
                events.append(
                    f"Dialogue: 0,{fmt_ass_time(st_s)},{fmt_ass_time(en_s)},Default,,0,0,{mv + int(round(base_fs * 1.55))},,{{\\fad(100,100)}}{setup}"
                )
            events.append(
                f"Dialogue: 1,{fmt_ass_time(mid_s)},{fmt_ass_time(en_s)},{p_style},,0,0,{mv},,{{\\fad(70,110)\\fscx118\\fscy118\\t(0,150,\\fscx100\\fscy100)}}{punch}"
            )
            continue
        style = str(item.get("style", "Default"))
        hl_color = str(item.get("highlight_color", "#FFE02D"))
        txt = ass_highlight_text(str(item["text"]), hl_color)
        default_mv = mv if style in ("Default", "Punchline", "Joke", "Hindi") else int(item.get("margin_v", 0))
        override = ""
        if item.get("animate", True):
            if style in ("Meta", "MetaRight"):
                override = "{\\fad(180,220)}"
            elif style == "Quote":
                override = "{\\fad(350,400)\\fscx96\\fscy96\\t(0,500,\\fscx100\\fscy100)}"
            elif style == "Tag":
                override = "{\\fad(80,140)\\fscx115\\fscy115\\t(0,120,\\fscx100\\fscy100)}"
            elif style == "TitleTop":
                override = "{\\fad(100,200)\\fscx112\\fscy112\\t(0,180,\\fscx100\\fscy100)}"
            else:
                override = "{\\fad(90,90)}"
        if item.get("pos"):
            px, py = item["pos"]
            override = override[:-1] + f"\\pos({int(px)},{int(py)})}}" if override else f"{{\\pos({int(px)},{int(py)})}}"
        if item.get("align"):
            an = int(item["align"])
            override = override[:-1] + f"\\an{an}}}" if override else f"{{\\an{an}}}"
        events.append(
            f"Dialogue: 0,{fmt_ass_time(st_s)},{fmt_ass_time(en_s)},{style},,0,0,{default_mv},,{override}{txt}"
        )
    ass_path.write_text(ass_header + "\n".join(events) + "\n", encoding="utf-8")
    return srt_path, ass_path


def fit_filter_chain(width: int, height: int, fit: str, bg: str) -> str:
    if fit == "cover":
        return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1"
    if fit == "contain":
        return f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={bg},setsar=1"
    return (
        f"split=2[bg][fg];"
        f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur=24:6,eq=brightness=-0.12:saturation=0.85[bg_b];"
        f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fg_s];"
        f"[bg_b][fg_s]overlay=(W-w)/2:(H-h)/2,setsar=1"
    )


def decode_audio_pcm(path: Path, t_in: float = 0.0, t_dur: float | None = None, speed: float = 1.0, volume_db: float = 0.0) -> np.ndarray:
    """Decode any audio/video file to exact 48 kHz float32 stereo numpy array."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        wav_path = Path(tf.name)
    try:
        cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
        if t_in > 0:
            cmd += ["-ss", f"{t_in:.6f}"]
        cmd += ["-i", str(path)]
        if t_dur is not None:
            cmd += ["-t", f"{t_dur:.6f}"]
        af = ["aformat=sample_rates=48000:channel_layouts=stereo", "aresample=48000:async=1:first_pts=0", "asetpts=PTS-STARTPTS"]
        rem = speed
        while rem > 2.0:
            af.append("atempo=2.0")
            rem /= 2.0
        while rem < 0.5:
            af.append("atempo=0.5")
            rem /= 0.5
        if abs(rem - 1.0) > 0.005:
            af.append(f"atempo={rem:.4f}")
        if abs(volume_db) > 0.01:
            af.append(f"volume={volume_db:.2f}dB")
        cmd += ["-vn", "-af", ",".join(af), "-c:a", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", "2", str(wav_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"Audio decode failed for {path}: {proc.stderr[:400]}")
        data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
        assert sr == SAMPLE_RATE
        return data
    finally:
        wav_path.unlink(missing_ok=True)


def apply_fade(arr: np.ndarray, fade_in_s: float = 0.0, fade_out_s: float = 0.0) -> np.ndarray:
    out = arr.copy()
    n = out.shape[0]
    if fade_in_s > 0:
        fi = min(n, max(1, int(round(fade_in_s * SAMPLE_RATE))))
        out[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
    if fade_out_s > 0:
        fo = min(n, max(1, int(round(fade_out_s * SAMPLE_RATE))))
        out[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
    return out


def db_to_lin(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def compute_duck_envelope(speech: np.ndarray, duck_db: float = -13.0, threshold_db: float = -34.0, attack_ms: float = 25.0, release_ms: float = 420.0) -> np.ndarray:
    """Build a smooth, click-free per-sample gain curve for music ducking under speech."""
    n = speech.shape[0]
    hop = 480  # 10 ms frame
    num_frames = int(np.ceil(n / hop))
    mono = np.mean(np.abs(speech), axis=1)
    thr = db_to_lin(threshold_db)
    duck_lin = db_to_lin(duck_db)

    atk_coef = float(np.exp(-10.0 / max(1.0, attack_ms)))
    rel_coef = float(np.exp(-10.0 / max(1.0, release_ms)))

    gain_frames = np.ones(num_frames, dtype=np.float32)
    cur = 1.0
    for f in range(num_frames):
        s0 = f * hop
        s1 = min(n, s0 + hop)
        rms = float(np.sqrt(np.mean(mono[s0:s1] ** 2) + 1e-12))
        target = duck_lin if rms > thr else 1.0
        coef = atk_coef if target < cur else rel_coef
        cur = coef * cur + (1.0 - coef) * target
        gain_frames[f] = cur

    x_frames = np.arange(num_frames, dtype=np.float32) * hop
    return np.interp(np.arange(n, dtype=np.float32), x_frames, gain_frames).astype(np.float32)


def render_video_segment(
    clip: dict[str, Any],
    idx: int,
    base_dir: Path,
    tmp_dir: Path,
    width: int,
    height: int,
    fps: float,
    bg: str,
    global_grade: Any,
    threads: int,
    dry_run: bool,
) -> tuple[Path, Path, int, float, bool]:
    """Render video-only CFR MP4 + sample-exact 48kHz stereo PCM WAV locked to the same timestamps."""
    src = resolve_path(clip["path"], base_dir)
    info = probe_media(src)
    src_dur = get_duration(info)
    t_in = float(clip.get("in", 0.0))
    t_out = float(clip.get("out", src_dur)) if clip.get("out") is not None else src_dur
    speed = max(0.5, min(4.0, float(clip.get("speed", 1.0))))
    raw_dur = max(0.05, t_out - t_in)
    frames = max(1, int(round((raw_dur / speed) * fps)))
    exact_dur = frames / fps
    exact_samples = int(round(exact_dur * SAMPLE_RATE))

    keep_audio = bool(clip.get("keep_audio", True))
    clip_has_audio = has_audio_stream(info) and keep_audio
    is_speech = bool(clip.get("is_speech", True)) and clip_has_audio
    vol_db = float(clip.get("volume_db", 0.0))
    audio_fade_s = max(0.0, float(clip.get("audio_fade_ms", 25)) / 1000.0)
    fit = str(clip.get("fit", "cover"))
    punch_in = float(clip.get("punch_in", 1.0))
    zoom_from = float(clip.get("zoom_from", 1.0))
    zoom_to = float(clip.get("zoom_to", 1.0))
    vignette = bool(clip.get("vignette", False))
    grade = clip["color_grade"] if "color_grade" in clip else global_grade
    grade_f = build_grade_filter(grade, base_dir)
    flash_in = float(clip.get("flash_in", 0.0))
    v_fade_in = float(clip.get("fade_in", 0.0))
    v_fade_out = float(clip.get("fade_out", 0.0))

    seg_mp4 = tmp_dir / f"seg_{idx:03d}.mp4"
    seg_wav = tmp_dir / f"seg_{idx:03d}.wav"

    is_hdr = is_hdr_stream(info)
    pre_vf: list[str] = []
    if is_hdr:
        pre_vf.append(
            "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
        )
    rotate = str(clip.get("rotate", "")).lower()
    if rotate in ("cw", "90", "90cw"):
        pre_vf.append("transpose=1")
    elif rotate in ("ccw", "-90", "270", "90ccw"):
        pre_vf.append("transpose=2")
    elif rotate == "180":
        pre_vf.append("hflip,vflip")
    if abs(speed - 1.0) > 0.01:
        pre_vf.append(f"setpts=PTS/{speed:.6f}")

    post_vf = [f"fps={fps:g}", "settb=AVTB", "setpts=PTS-STARTPTS", "format=yuv420p"]
    if abs(zoom_to - zoom_from) > 0.002:
        z_expr = f"{zoom_from:.4f}+({zoom_to - zoom_from:.4f})*min(1\\,t/{max(0.05, exact_dur):.4f})"
        post_vf.append(f"scale=w='iw*({z_expr})':h='ih*({z_expr})':eval=frame,crop={width}:{height}")
    elif punch_in > 1.001:
        post_vf.append(f"scale=iw*{punch_in:.4f}:ih*{punch_in:.4f},crop={width}:{height}")
    if grade_f:
        post_vf.append(grade_f)
    if vignette:
        post_vf.append("vignette=angle=PI/6")
    if flash_in > 0:
        post_vf.append(f"fade=t=in:st=0:d={flash_in:.3f}:color=white")
    if v_fade_in > 0:
        post_vf.append(f"fade=t=in:st=0:d={v_fade_in:.3f}")
    if v_fade_out > 0 and exact_dur > v_fade_out:
        post_vf.append(f"fade=t=out:st={exact_dur - v_fade_out:.3f}:d={v_fade_out:.3f}")

    prefix = f"{','.join(pre_vf)}," if pre_vf else ""
    fc = f"[0:v]{prefix}{fit_filter_chain(width, height, fit, bg)},{','.join(post_vf)}[vout]"

    # Hybrid seek: fast seek to ~2s before t_in, then frame-accurate output seek for PERFECT A/V lock!
    fast_ss = max(0.0, t_in - 2.0)
    fine_ss = t_in - fast_ss

    cmd = [
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{fast_ss:.6f}", "-i", str(src),
        "-ss", f"{fine_ss:.6f}", "-t", f"{raw_dur:.6f}",
        "-filter_complex", fc,
        "-map", "[vout]", "-an",
        "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p",
        "-r", f"{fps:g}", "-fps_mode", "cfr", "-video_track_timescale", "90000",
        "-threads", str(threads),
        str(seg_mp4),
    ]
    run_cmd(cmd, dry_run=dry_run, label=f"Seg {idx+1} (video): {src.name} [{t_in:.2f}-{t_out:.2f}s -> {frames}f/{exact_dur:.3f}s, audio={'yes' if clip_has_audio else 'silent'}, hdr={'tonemap' if is_hdr else 'no'}]")

    # Verify ACTUAL encoded frame count (VFR EOF can emit fewer frames than requested)
    if not dry_run and seg_mp4.exists():
        pr = probe_media(seg_mp4)
        vst = next((s for s in pr.get("streams", []) if s.get("codec_type") == "video"), {})
        if vst.get("nb_frames"):
            actual_frames = int(vst["nb_frames"])
            if actual_frames > 0 and actual_frames != frames:
                print(f"[render]   note: {src.name} emitted {actual_frames}f (expected {frames}f); locking PCM audio to exact video duration")
                frames = actual_frames
                exact_dur = frames / fps
                exact_samples = int(round(exact_dur * SAMPLE_RATE))

    # Extract sample-exact PCM audio using the EXACT same fast_ss + fine_ss!
    if not dry_run:
        if clip_has_audio:
            af = [
                "aformat=sample_rates=48000:channel_layouts=stereo",
                "aresample=48000:async=1:first_pts=0",
                "asetpts=PTS-STARTPTS",
            ]
            rem = speed
            while rem > 2.0:
                af.append("atempo=2.0")
                rem /= 2.0
            while rem < 0.5:
                af.append("atempo=0.5")
                rem /= 0.5
            if abs(rem - 1.0) > 0.005:
                af.append(f"atempo={rem:.6f}")
            if abs(vol_db) > 0.01:
                af.append(f"volume={vol_db:.2f}dB")
            for mwin in clip.get("mute_windows", []):
                ms, me = float(mwin[0]), float(mwin[1])
                af.append(f"volume=enable='between(t,{ms:.3f},{me:.3f})':volume=0")
            acmd = [
                FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{fast_ss:.6f}", "-i", str(src),
                "-ss", f"{fine_ss:.6f}", "-t", f"{raw_dur:.6f}",
                "-vn", "-af", ",".join(af),
                "-c:a", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", "2",
                str(seg_wav),
            ]
            run_cmd(acmd)
            pcm, _ = sf.read(str(seg_wav), dtype="float32", always_2d=True)
            if pcm.shape[0] < exact_samples:
                pcm = np.pad(pcm, ((0, exact_samples - pcm.shape[0]), (0, 0)))
            else:
                pcm = pcm[:exact_samples]
            pcm = apply_fade(pcm, audio_fade_s, audio_fade_s)
        else:
            pcm = np.zeros((exact_samples, 2), dtype=np.float32)
        sf.write(str(seg_wav), pcm, SAMPLE_RATE, subtype="PCM_16")

    return seg_mp4, seg_wav, frames, exact_dur, is_speech


def render_photo_segment(
    clip: dict[str, Any],
    idx: int,
    base_dir: Path,
    tmp_dir: Path,
    width: int,
    height: int,
    fps: float,
    bg: str,
    global_grade: Any,
    threads: int,
    dry_run: bool,
) -> tuple[Path, Path, int, float, bool]:
    src = resolve_path(clip["path"], base_dir)
    img_path = prepare_image_input(src, tmp_dir, idx)
    req_dur = max(0.1, float(clip.get("duration", 3.0)))
    frames = max(1, int(round(req_dur * fps)))
    exact_dur = frames / fps
    exact_samples = int(round(exact_dur * SAMPLE_RATE))

    zoom_from = float(clip.get("zoom_from", 1.0))
    zoom_to = float(clip.get("zoom_to", 1.04))
    fit = str(clip.get("fit", "cover"))
    grade = clip["color_grade"] if "color_grade" in clip else global_grade
    grade_f = build_grade_filter(grade, base_dir)
    vignette = bool(clip.get("vignette", False))
    flash_in = float(clip.get("flash_in", 0.0))
    v_fade_in = float(clip.get("fade_in", 0.0))
    v_fade_out = float(clip.get("fade_out", 0.0))

    seg_mp4 = tmp_dir / f"seg_{idx:03d}.mp4"
    seg_wav = tmp_dir / f"seg_{idx:03d}.wav"

    canvas_chain = fit_filter_chain(width, height, fit, bg)
    if abs(zoom_to - zoom_from) > 0.001 or zoom_from > 1.001:
        denom = max(1, frames - 1)
        z_expr = f"{zoom_from:.5f}+({zoom_to - zoom_from:.5f})*(on/{denom})"
        pan_mode = str(clip.get("pan", "center"))
        if pan_mode == "left_to_right":
            x_expr = f"(iw-iw/zoom)*(on/{denom})"
        elif pan_mode == "right_to_left":
            x_expr = f"(iw-iw/zoom)*(1-on/{denom})"
        else:
            x_expr = "iw/2-(iw/zoom/2)"
        motion = f"zoompan=z='{z_expr}':x='{x_expr}':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps:g}"
    else:
        motion = f"fps={fps:g}"

    post_vf = [motion, f"fps={fps:g}", "settb=AVTB", "setpts=PTS-STARTPTS", "format=yuv420p"]
    if grade_f:
        post_vf.append(grade_f)
    if vignette:
        post_vf.append("vignette=angle=PI/6")
    if flash_in > 0:
        post_vf.append(f"fade=t=in:st=0:d={flash_in:.3f}:color=white")
    if v_fade_in > 0:
        post_vf.append(f"fade=t=in:st=0:d={v_fade_in:.3f}")
    if v_fade_out > 0 and exact_dur > v_fade_out:
        post_vf.append(f"fade=t=out:st={exact_dur - v_fade_out:.3f}:d={v_fade_out:.3f}")

    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
    if abs(zoom_to - zoom_from) <= 0.001 and zoom_from <= 1.001:
        cmd += ["-loop", "1", "-t", f"{exact_dur:.6f}", "-i", str(img_path)]
    else:
        cmd += ["-i", str(img_path)]
    cmd += [
        "-vf", f"{canvas_chain},{','.join(post_vf)}",
        "-an", "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p",
        "-r", f"{fps:g}", "-fps_mode", "cfr", "-video_track_timescale", "90000",
        "-threads", str(threads),
        str(seg_mp4),
    ]
    run_cmd(cmd, dry_run=dry_run, label=f"Seg {idx+1} (photo): {src.name} [{frames}f/{exact_dur:.3f}s, zoom {zoom_from:.2f}->{zoom_to:.2f}]")

    if not dry_run:
        sf.write(str(seg_wav), np.zeros((exact_samples, 2), dtype=np.float32), SAMPLE_RATE, subtype="PCM_16")
    return seg_mp4, seg_wav, frames, exact_dur, False


def build_master_audio_pcm(
    seg_infos: list[tuple[Path, Path, int, float, bool]],
    voice_items: list[dict[str, Any]],
    music_items: list[dict[str, Any]],
    sfx_items: list[dict[str, Any]],
    duck_cfg: dict[str, Any],
    loudnorm_cfg: dict[str, Any],
    base_dir: Path,
    tmp_dir: Path,
    total_dur: float,
) -> tuple[Path, bool]:
    """Assemble sample-exact 48 kHz stereo PCM master mix with smooth RMS ducking + two-pass loudnorm."""
    total_samples = int(round(total_dur * SAMPLE_RATE))

    # 1. Concatenate segment audio (EXACT sample count, zero AAC drift!)
    speech_chunks: list[np.ndarray] = []
    speech_mask = np.zeros(total_samples, dtype=np.float32)
    pos = 0
    any_clip_audio = False
    for _, wav_p, _, dur, is_sp in seg_infos:
        data, _ = sf.read(str(wav_p), dtype="float32", always_2d=True)
        speech_chunks.append(data)
        if is_sp:
            any_clip_audio = True
            speech_mask[pos:min(total_samples, pos + data.shape[0])] = 1.0
        pos += data.shape[0]
    speech_bus = np.concatenate(speech_chunks, axis=0) if speech_chunks else np.zeros((total_samples, 2), dtype=np.float32)
    if speech_bus.shape[0] < total_samples:
        speech_bus = np.pad(speech_bus, ((0, total_samples - speech_bus.shape[0]), (0, 0)))
    else:
        speech_bus = speech_bus[:total_samples]

    # 2. Mix voice[] notes into speech_bus
    has_voice = bool(voice_items)
    for vitem in voice_items:
        vsrc = resolve_path(vitem["path"], base_dir)
        vin = float(vitem.get("in", 0.0))
        vinfo = probe_media(vsrc)
        vout = float(vitem.get("out", get_duration(vinfo)))
        arr = decode_audio_pcm(vsrc, vin, max(0.05, vout - vin), volume_db=float(vitem.get("volume_db", 0.0)))
        arr = apply_fade(arr, float(vitem.get("fade_in", 0.03)), float(vitem.get("fade_out", 0.03)))
        s0 = max(0, int(round(float(vitem.get("start", 0.0)) * SAMPLE_RATE)))
        s1 = min(total_samples, s0 + arr.shape[0])
        if s1 > s0:
            speech_bus[s0:s1] += arr[:s1 - s0]
            speech_mask[s0:s1] = 1.0

    # 3. Build ducking curve from real speech segments only (so photos don't pump!)
    duck_enabled = bool(duck_cfg.get("enabled", True)) and (any_clip_audio or has_voice)
    if duck_enabled:
        duck_db = float(duck_cfg.get("duck_db", -12.5))
        thr_db = float(duck_cfg.get("threshold_db", -34.0))
        atk_ms = float(duck_cfg.get("attack_ms", 25.0))
        rel_ms = float(duck_cfg.get("release_ms", 420.0))
        duck_source = speech_bus * speech_mask[:, None]
        duck_env = compute_duck_envelope(duck_source, duck_db=duck_db, threshold_db=thr_db, attack_ms=atk_ms, release_ms=rel_ms)
    else:
        duck_env = np.ones(total_samples, dtype=np.float32)

    # 4. Mix music[] tracks with exact offsets, looping, fades, and per-track ducking
    music_duck_bus = np.zeros((total_samples, 2), dtype=np.float32)
    music_flat_bus = np.zeros((total_samples, 2), dtype=np.float32)
    for mitem in music_items:
        msrc = resolve_path(mitem["path"], base_dir)
        mstart = max(0.0, float(mitem.get("start", 0.0)))
        mend = min(total_dur, float(mitem.get("end", total_dur)))
        mdur = max(0.05, mend - mstart)
        moff = float(mitem.get("offset", 0.0))
        mvol = float(mitem.get("volume_db", -8.0))
        mfi = float(mitem.get("fade_in", 0.8))
        mfo = float(mitem.get("fade_out", 1.5))
        need_samples = int(round(mdur * SAMPLE_RATE))

        if mitem.get("loop"):
            full_arr = decode_audio_pcm(msrc, 0.0, None, volume_db=mvol)
            if full_arr.shape[0] == 0:
                continue
            off_s = int(round(moff * SAMPLE_RATE)) % full_arr.shape[0]
            rolled = np.roll(full_arr, -off_s, axis=0)
            reps = int(np.ceil(need_samples / rolled.shape[0]))
            arr = np.tile(rolled, (reps, 1))[:need_samples]
        else:
            arr = decode_audio_pcm(msrc, moff, mdur, volume_db=mvol)
            if arr.shape[0] < need_samples:
                arr = np.pad(arr, ((0, need_samples - arr.shape[0]), (0, 0)))
            else:
                arr = arr[:need_samples]
        arr = apply_fade(arr, min(mfi, mdur / 2), min(mfo, mdur / 2))
        s0 = int(round(mstart * SAMPLE_RATE))
        s1 = min(total_samples, s0 + arr.shape[0])
        if s1 > s0:
            if bool(mitem.get("duck", True)) and duck_enabled:
                music_duck_bus[s0:s1] += arr[:s1 - s0]
            else:
                music_flat_bus[s0:s1] += arr[:s1 - s0]

    # 5. Mix SFX[] at exact sample positions
    sfx_bus = np.zeros((total_samples, 2), dtype=np.float32)
    for sitem in sfx_items:
        ssrc = resolve_path(sitem["path"], base_dir)
        sstart = max(0.0, float(sitem.get("start", 0.0)))
        sdur = sitem.get("duration")
        arr = decode_audio_pcm(ssrc, float(sitem.get("in", 0.0)), float(sdur) if sdur else None, volume_db=float(sitem.get("volume_db", -5.0)))
        arr = apply_fade(arr, float(sitem.get("fade_in", 0.008)), float(sitem.get("fade_out", 0.02)))
        s0 = int(round(sstart * SAMPLE_RATE))
        s1 = min(total_samples, s0 + arr.shape[0])
        if s1 > s0:
            sfx_bus[s0:s1] += arr[:s1 - s0]

    # Combine all buses cleanly in float64
    mix = speech_bus.astype(np.float64) + (music_duck_bus.astype(np.float64) * duck_env[:, None]) + music_flat_bus.astype(np.float64) + sfx_bus.astype(np.float64)
    has_audio = bool(np.max(np.abs(mix)) > 1e-5)
    if not has_audio:
        return tmp_dir / "master_mix.wav", False

    # Soft peak safety before loudnorm (avoid hard digital clip)
    peak = float(np.max(np.abs(mix)))
    if peak > 0.98:
        mix = mix / peak * 0.98

    raw_mix_wav = tmp_dir / "master_raw.wav"
    sf.write(str(raw_mix_wav), mix.astype(np.float32), SAMPLE_RATE, subtype="PCM_24")

    if not loudnorm_cfg.get("enabled", True):
        return raw_mix_wav, True

    ti = float(loudnorm_cfg.get("target_i", -14.0))
    tp = float(loudnorm_cfg.get("target_tp", -1.0))
    lra = float(loudnorm_cfg.get("target_lra", 11.0))

    # Two-pass EBU R128 loudnorm on pure PCM WAV (sample-exact, zero timestamp shift!)
    pass1 = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", str(raw_mix_wav), "-af", f"loudnorm=I={ti}:TP={tp}:LRA={lra}:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", pass1.stderr, re.DOTALL)
    norm_wav = tmp_dir / "master_norm.wav"
    if m:
        stats = json.loads(m.group(0))
        ln_filter = (
            f"loudnorm=I={ti}:TP={tp}:LRA={lra}:"
            f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
            f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}:linear=true:print_format=summary,"
            f"aresample={SAMPLE_RATE}"
        )
    else:
        ln_filter = f"loudnorm=I={ti}:TP={tp}:LRA={lra},aresample={SAMPLE_RATE}"

    run_cmd(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", str(raw_mix_wav), "-af", ln_filter, "-c:a", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-ac", "2", str(norm_wav)],
        label=f"Two-pass loudnorm (target {ti} LUFS / {tp} dBTP)",
    )

    # Guarantee EXACT sample count = total_samples
    norm_data, _ = sf.read(str(norm_wav), dtype="float32", always_2d=True)
    if norm_data.shape[0] < total_samples:
        norm_data = np.pad(norm_data, ((0, total_samples - norm_data.shape[0]), (0, 0)))
    else:
        norm_data = norm_data[:total_samples]
    sf.write(str(norm_wav), norm_data, SAMPLE_RATE, subtype="PCM_16")
    return norm_wav, True


def render_timeline(
    timeline_path: Path,
    base_dir_arg: str | None = None,
    output_arg: str | None = None,
    preset_override: str | None = None,
    crf_override: int | None = None,
    encoder_override: str | None = None,
    threads_override: int | None = None,
    dry_run: bool = False,
) -> Path:
    data = json.loads(timeline_path.read_text(encoding="utf-8"))
    base_dir = infer_base_dir(timeline_path, base_dir_arg)

    fmt = data.get("format", {})
    width = int(fmt.get("width", 1920))
    height = int(fmt.get("height", 1080))
    fps = float(fmt.get("fps", 30))
    bg = str(fmt.get("background", "#111318"))
    global_grade = data.get("color_grade", "none")

    encoder = encoder_override or os.environ.get("TRIP_ENCODER", "libx264")
    x264_preset = preset_override or os.environ.get("TRIP_X264_PRESET", "veryfast")
    crf = crf_override if crf_override is not None else int(data.get("crf", 20))
    threads = threads_override or int(os.environ.get("OMP_NUM_THREADS", "4"))

    out_rel = output_arg or data.get("output") or f"exports/{data.get('name', timeline_path.stem)}.mp4"
    out_path = Path(out_rel) if Path(out_rel).is_absolute() else (base_dir / out_rel).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    clips = data.get("clips", [])
    if not clips:
        raise ValueError("Timeline must contain at least one entry in 'clips'.")

    voice_items = data.get("voice", [])
    music_items = data.get("music", [])
    sfx_items = data.get("sfx", [])
    overlays = data.get("overlays", [])
    captions_cfg = data.get("captions", {}) or {}
    loudnorm_cfg = data.get("loudnorm", {"enabled": True, "target_i": -14.0, "target_tp": -1.0, "target_lra": 11.0})
    duck_cfg = data.get("audio_ducking", {"enabled": True, "duck_db": -12.5, "threshold_db": -34.0, "attack_ms": 25.0, "release_ms": 420.0})

    tmp_root = STUDIO_ROOT / "tools" / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="trip_render_", dir=str(tmp_root)) as tmp:
        tmp_dir = Path(tmp)

        seg_infos: list[tuple[Path, Path, int, float, bool]] = []
        for idx, clip in enumerate(clips):
            clip_type = clip.get("type") or ("photo" if Path(clip["path"]).suffix.lower() in IMAGE_EXTS else "video")
            if clip_type == "photo":
                seg_infos.append(render_photo_segment(clip, idx, base_dir, tmp_dir, width, height, fps, bg, global_grade, threads, dry_run))
            elif clip_type == "video":
                seg_infos.append(render_video_segment(clip, idx, base_dir, tmp_dir, width, height, fps, bg, global_grade, threads, dry_run))
            else:
                raise ValueError(f"Unsupported clip type '{clip_type}' at index {idx}")

        total_frames = sum(f for _, _, f, _, _ in seg_infos)
        total_dur = total_frames / fps

        # Concat video-only segments cleanly
        concat_list = tmp_dir / "concat.txt"
        concat_list.write_text("".join(f"file '{p.as_posix()}'\n" for p, _, _, _, _ in seg_infos), encoding="utf-8")
        base_video = tmp_dir / "base_video.mp4"
        run_cmd(
            [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(base_video)],
            dry_run=dry_run,
            label=f"Concatenating {len(seg_infos)} video-only segment(s) ({total_frames}f = {total_dur:.3f}s)",
        )

        # Lock master audio EXACTLY to actual concatenated video duration (fixes 1.2s tail drift!)
        if not dry_run and base_video.exists():
            bv_info = probe_media(base_video)
            bv_v = next((s for s in bv_info.get("streams", []) if s.get("codec_type") == "video"), {})
            bv_frames = int(bv_v["nb_frames"]) if bv_v.get("nb_frames") else total_frames
            bv_dur = float(bv_v["duration"]) if bv_v.get("duration") else (bv_frames / fps)
            if abs(bv_dur - total_dur) > 0.005:
                print(f"[render]   locking master audio to actual base_video: {bv_frames}f = {bv_dur:.3f}s (planned {total_frames}f = {total_dur:.3f}s)")
                total_frames = bv_frames
                total_dur = bv_dur

        # Build sample-exact PCM audio master mix
        master_wav: Path | None = None
        has_any_audio = False
        if not dry_run:
            master_wav, has_any_audio = build_master_audio_pcm(
                seg_infos, voice_items, music_items, sfx_items, duck_cfg, loudnorm_cfg, base_dir, tmp_dir, total_dur
            )
            print(f"[render] Master PCM audio ready: has_audio={has_any_audio}, exact_dur={total_dur:.3f}s")

        # Captions
        caption_file: Path | None = None
        if captions_cfg.get("burn_in", True):
            if captions_cfg.get("items"):
                _, ass_path = write_captions_from_items(
                    captions_cfg["items"], width, height, out_path.with_suffix(""), captions_cfg.get("fonts")
                )
                caption_file = ass_path
                print(f"[render] Generated captions: {ass_path.name} & {ass_path.with_suffix('.srt').name}")
            elif captions_cfg.get("file"):
                caption_file = resolve_path(captions_cfg["file"], base_dir)
        elif captions_cfg.get("items"):
            write_captions_from_items(
                captions_cfg["items"], width, height, out_path.with_suffix(""), captions_cfg.get("fonts")
            )

        # Build final video filter_complex (overlays + libass captions with fontsdir)
        inputs: list[str] = ["-i", str(base_video)]
        next_in = 1
        fc_parts: list[str] = []
        v_cur = "[0:v]"

        for o_idx, ovl in enumerate(overlays):
            src = resolve_path(ovl["path"], base_dir)
            tw = int(ovl["width"]) if ovl.get("width") is not None else None
            th = int(ovl["height"]) if ovl.get("height") is not None else None
            prep_path, is_img, is_prescaled = prepare_overlay_input(src, tmp_dir, o_idx, tw, th)
            st = float(ovl.get("start", 0.0))
            en = float(ovl.get("end", total_dur))
            ovl_dur = max(0.05, en - st)
            fi = float(ovl.get("fade_in", 0.12))
            fo = float(ovl.get("fade_out", 0.15))
            opacity = float(ovl.get("opacity", 1.0))
            x_expr = str(ovl.get("x", "(W-w)/2"))
            y_expr = str(ovl.get("y", "(H-h)/2"))

            if is_img:
                inputs += ["-loop", "1", "-t", f"{ovl_dur:.4f}", "-i", str(prep_path)]
            else:
                if ovl.get("loop"):
                    inputs += ["-stream_loop", "-1"]
                inputs += ["-t", f"{ovl_dur:.4f}", "-i", str(prep_path)]

            ovl_chain = [f"fps={fps:g}", "settb=AVTB", "format=rgba"]
            if (tw or th) and not is_prescaled:
                ovl_chain.append(f"scale={tw or -1}:{th or -1}")
            if isinstance(ovl.get("chroma_key"), dict):
                ck = ovl["chroma_key"]
                ovl_chain.append(f"colorkey={ck.get('color','0x00FF00')}:{ck.get('similarity',0.15)}:{ck.get('blend',0.08)}")
            if opacity < 0.999:
                ovl_chain.append(f"colorchannelmixer=aa={opacity:.3f}")
            if fi > 0:
                ovl_chain.append(f"fade=t=in:st=0:d={fi:.3f}:alpha=1")
            if fo > 0 and ovl_dur > fo:
                ovl_chain.append(f"fade=t=out:st={ovl_dur - fo:.3f}:d={fo:.3f}:alpha=1")
            ovl_chain.append(f"setpts=PTS-STARTPTS+{st:.4f}/TB")

            ovl_lbl = f"[ovl_{o_idx}]"
            v_next = f"[v_o{o_idx}]"
            fc_parts.append(f"[{next_in}:v]{','.join(ovl_chain)}{ovl_lbl}")
            if ovl.get("blend_screen"):
                fc_parts.append(f"{v_cur}{ovl_lbl}blend=all_mode=screen:enable='between(t,{st:.4f},{en:.4f})'{v_next}")
            else:
                fc_parts.append(f"{v_cur}{ovl_lbl}overlay=x='{x_expr}':y='{y_expr}':eof_action=pass:format=auto:enable='between(t,{st:.4f},{en:.4f})'{v_next}")
            v_cur = v_next
            next_in += 1

        if caption_file:
            esc = ff_filter_path(caption_file)
            fonts_dir = STUDIO_ROOT / "assets" / "fonts"
            fdir_opt = f":fontsdir='{ff_filter_path(fonts_dir)}'" if fonts_dir.is_dir() else ""
            filt = f"ass=filename='{esc}'{fdir_opt}" if caption_file.suffix.lower() == ".ass" else f"subtitles=filename='{esc}'{fdir_opt}"
            v_next = "[v_cap]"
            fc_parts.append(f"{v_cur}{filt}{v_next}")
            v_cur = v_next

        use_vaapi = encoder == "h264_vaapi" and Path("/dev/dri/renderD128").exists()
        fc_parts.append(f"{v_cur}fps={fps:g},format={'nv12,hwupload' if use_vaapi else 'yuv420p'}[vfinal]")

        audio_in_args: list[str] = []
        audio_map: list[str] = ["-an"]
        if master_wav and has_any_audio:
            audio_idx = next_in
            audio_in_args = ["-i", str(master_wav)]
            audio_map = ["-map", f"{audio_idx}:a", "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", "2"]

        final_cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error"]
        if use_vaapi:
            final_cmd += ["-vaapi_device", "/dev/dri/renderD128"]
        final_cmd += inputs + audio_in_args + [
            "-filter_complex", ";".join(fc_parts),
            "-map", "[vfinal]",
        ] + audio_map

        if use_vaapi:
            final_cmd += ["-c:v", "h264_vaapi", "-qp", str(crf)]
        else:
            final_cmd += ["-c:v", "libx264", "-preset", x264_preset, "-crf", str(crf), "-pix_fmt", "yuv420p", "-threads", str(threads)]

        final_cmd += ["-r", f"{fps:g}", "-fps_mode", "cfr", "-movflags", "+faststart", "-t", f"{total_dur:.6f}", str(out_path)]
        run_cmd(final_cmd, dry_run=dry_run, label=f"Muxing & encoding final output: {out_path.name} ({width}x{height}@{fps:g}fps, {total_frames}f)")

        if not dry_run:
            out_info = probe_media(out_path)
            size_mb = out_path.stat().st_size / (1024 * 1024)
            print(f"[render] DONE: {out_path} | size={size_mb:.2f} MB")
            for st in out_info.get("streams", []):
                print(
                    f"  stream {st.get('codec_type')}:{st.get('codec_name')} "
                    f"start={st.get('start_time')} dur={st.get('duration')} nb_frames={st.get('nb_frames')}"
                )
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a TripStudio JSON timeline to MP4 (sample-exact 48kHz PCM engine).")
    parser.add_argument("timeline")
    parser.add_argument("--base-dir")
    parser.add_argument("--output")
    parser.add_argument("--preset")
    parser.add_argument("--crf", type=int)
    parser.add_argument("--encoder", choices=["libx264", "h264_vaapi"])
    parser.add_argument("--threads", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    render_timeline(
        Path(args.timeline),
        base_dir_arg=args.base_dir,
        output_arg=args.output,
        preset_override=args.preset,
        crf_override=args.crf,
        encoder_override=args.encoder,
        threads_override=args.threads,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
