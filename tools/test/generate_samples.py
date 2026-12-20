#!/usr/bin/env python3
"""Generate deterministic synthetic test media under tools/test/ for setup verification.
Never touches personal media under projects/.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import struct
import subprocess
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

STUDIO_ROOT = Path(__file__).resolve().parents[2]
TEST_DIR = Path(__file__).resolve().parent
MEDIA_DIR = TEST_DIR / "media"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)


def find_bin(name: str) -> str:
    local = STUDIO_ROOT / "tools" / "bin" / name
    if local.is_file():
        return str(local)
    return shutil.which(name) or name


FFMPEG = find_bin("ffmpeg")


def run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Failed: {' '.join(cmd)}\n{proc.stderr[-1500:]}")


def make_photo(path: Path, size: tuple[int, int], title: str, subtitle: str, bg_top: tuple[int, int, int], bg_bot: tuple[int, int, int]) -> None:
    w, h = size
    im = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(im)
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(bg_top[0] * (1 - t) + bg_bot[0] * t)
        g = int(bg_top[1] * (1 - t) + bg_bot[1] * t)
        b = int(bg_top[2] * (1 - t) + bg_bot[2] * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b))
    # Subtle geometric mountain/horizon shapes so it looks like a real scenic card
    draw.polygon([(0, int(h * 0.78)), (int(w * 0.28), int(h * 0.48)), (int(w * 0.56), int(h * 0.78))], fill=(26, 35, 52))
    draw.polygon([(int(w * 0.36), int(h * 0.80)), (int(w * 0.72), int(h * 0.42)), (w, int(h * 0.80))], fill=(18, 25, 38))
    draw.ellipse([int(w * 0.72), int(h * 0.16), int(w * 0.72) + 120, int(h * 0.16) + 120], fill=(255, 218, 70))

    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 72 if w > h else 64)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
    except OSError:
        font_lg = ImageFont.load_default()
        font_sm = ImageFont.load_default()
    draw.text((w // 2, int(h * 0.30)), title, fill=(255, 255, 255), font=font_lg, anchor="mm")
    draw.text((w // 2, int(h * 0.38)), subtitle, fill=(255, 218, 70), font=font_sm, anchor="mm")
    im.save(path, quality=92)


def make_music_wav(path: Path, duration_s: float = 10.0, bpm: float = 120.0, sr: int = 44100) -> None:
    """Synthesize a clean rhythmic pulse + warm chord pad for beat detection & ducking tests."""
    n = int(duration_s * sr)
    beat_period = 60.0 / bpm
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            t = i / sr
            # Warm C major triad pad
            pad = 0.12 * (
                math.sin(2 * math.pi * 261.63 * t)
                + math.sin(2 * math.pi * 329.63 * t)
                + math.sin(2 * math.pi * 392.00 * t)
            )
            # Clear kick/percussion pulse on every beat for Librosa beat tracking
            phase = t % beat_period
            kick = 0.35 * math.exp(-phase * 28.0) * math.sin(2 * math.pi * (110.0 * math.exp(-phase * 12.0) + 45.0) * phase)
            sample = max(-0.95, min(0.95, pad + kick))
            val = int(sample * 32767)
            frames.extend(struct.pack("<hh", val, val))
        wf.writeframes(bytes(frames))


def make_sfx_wav(path: Path, sr: int = 44100) -> None:
    """Short chime pop sound effect (0.4s)."""
    dur = 0.4
    n = int(dur * sr)
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            t = i / sr
            freq = 660.0 + 440.0 * (t / dur)
            env = math.exp(-t * 9.0) * min(1.0, t / 0.01)
            val = int(max(-0.95, min(0.95, 0.6 * env * math.sin(2 * math.pi * freq * t))) * 32767)
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def main() -> None:
    # 1. Landscape sample video WITH audio (4s, color bars/motion + tone)
    vid_audio = MEDIA_DIR / "clip_with_audio.mp4"
    run([
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=4",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
        "-af", "volume=0.35,afade=t=in:st=0:d=0.1,afade=t=out:st=3.8:d=0.2",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-shortest", str(vid_audio),
    ])

    # 2. Silent video clip (3s, NO audio stream — tests silent-clip handling)
    vid_silent = MEDIA_DIR / "clip_silent.mp4"
    run([
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "smptebars=size=1280x720:rate=30:duration=3",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-an", str(vid_silent),
    ])

    # 3. Two-scene clip for PySceneDetect test (2s blue, 2s orange, 2s green)
    vid_scenes = MEDIA_DIR / "clip_multiscene.mp4"
    run([
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=#1e40af:s=640x360:r=25:d=2",
        "-f", "lavfi", "-i", "color=c=#ea580c:s=640x360:r=25:d=2",
        "-f", "lavfi", "-i", "color=c=#15803d:s=640x360:r=25:d=2",
        "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]",
        "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        str(vid_scenes),
    ])

    # 4. Landscape & portrait sample photos (+ HEIC test file via pillow-heif)
    photo_land = MEDIA_DIR / "sample_photo.jpg"
    make_photo(photo_land, (1920, 1080), "SAMPLE PHOTO", "Ken Burns + Color Grade Test", (32, 64, 118), (220, 128, 72))

    photo_port = MEDIA_DIR / "sample_portrait.jpg"
    make_photo(photo_port, (1080, 1920), "PORTRAIT SHOT", "Vertical Blur-Fill Test", (24, 92, 98), (242, 166, 90))

    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        im = Image.open(photo_land)
        im.save(MEDIA_DIR / "sample_photo.heic", format="HEIF")
    except Exception as exc:
        print(f"[samples] HEIC generation skipped: {exc}")

    # 5. Music bed & SFX
    music_wav = MEDIA_DIR / "sample_music.wav"
    make_music_wav(music_wav, duration_s=10.0, bpm=120.0)
    sfx_wav = MEDIA_DIR / "sample_sfx.wav"
    make_sfx_wav(sfx_wav)

    # 6. Generate spoken test WAV via espeak-ng if available (else skip; whisper test handles gracefully)
    speech_wav = MEDIA_DIR / "sample_speech.wav"
    if shutil.which("espeak-ng"):
        run(["espeak-ng", "-s", "145", "-w", str(speech_wav), "Hello Rohit, welcome to Trip Studio. The video workstation is ready for editing."])
    elif shutil.which("espeak"):
        run(["espeak", "-s", "145", "-w", str(speech_wav), "Hello Rohit, welcome to Trip Studio. The video workstation is ready for editing."])

    # 7. Write landscape & portrait test timeline JSONs
    timeline_landscape = {
        "name": "sample_landscape",
        "output": "tools/test/out/sample_landscape.mp4",
        "format": {"width": 1280, "height": 720, "fps": 30, "preset": "landscape"},
        "color_grade": "warm_cinematic",
        "loudnorm": {"enabled": True, "target_i": -14.0, "target_tp": -1.0, "target_lra": 11.0},
        "audio_ducking": {"enabled": True, "threshold": 0.03, "ratio": 6, "attack_ms": 20, "release_ms": 300},
        "clips": [
            {"type": "video", "path": "tools/test/media/clip_with_audio.mp4", "in": 0.5, "out": 3.0, "keep_audio": True, "volume_db": -2.0},
            {"type": "video", "path": "tools/test/media/clip_silent.mp4", "in": 0.0, "out": 2.0, "keep_audio": True},
            {"type": "photo", "path": "tools/test/media/sample_photo.jpg", "duration": 2.5, "zoom_from": 1.0, "zoom_to": 1.05, "fade_out": 0.3}
        ],
        "music": [
            {"path": "tools/test/media/sample_music.wav", "start": 0.0, "end": 7.0, "volume_db": -10.0, "fade_in": 0.5, "fade_out": 1.0, "duck": True}
        ],
        "sfx": [
            {"path": "tools/test/media/sample_sfx.wav", "start": 2.5, "volume_db": -3.0}
        ],
        "overlays": [
            {"path": "assets/stickers/arrow.svg", "start": 2.7, "end": 4.3, "x": "W-w-120", "y": "120", "width": 200, "fade_in": 0.2, "fade_out": 0.2}
        ],
        "captions": {
            "burn_in": True,
            "items": [
                {"start": 0.3, "end": 2.3, "text": "Original sound + *ducked* music"},
                {"start": 2.7, "end": 4.3, "text": "Silent clip + *SVG* arrow"},
                {"start": 4.7, "end": 6.8, "text": "Photo *Ken Burns* + grade"}
            ]
        }
    }
    (TEST_DIR / "timeline_landscape.json").write_text(json.dumps(timeline_landscape, indent=2), encoding="utf-8")

    timeline_portrait = {
        "name": "sample_portrait",
        "output": "tools/test/out/sample_portrait.mp4",
        "format": {"width": 720, "height": 1280, "fps": 30, "preset": "portrait"},
        "color_grade": "neutral_punch",
        "loudnorm": {"enabled": True, "target_i": -14.0, "target_tp": -1.0, "target_lra": 11.0},
        "audio_ducking": {"enabled": True},
        "clips": [
            {"type": "video", "path": "tools/test/media/clip_silent.mp4", "in": 0.0, "out": 2.0, "fit": "contain_blur"},
            {"type": "photo", "path": "tools/test/media/sample_portrait.jpg", "duration": 2.0, "zoom_from": 1.0, "zoom_to": 1.04, "fit": "cover"}
        ],
        "music": [
            {"path": "tools/test/media/sample_music.wav", "start": 0.0, "end": 4.0, "volume_db": -9.0, "fade_in": 0.4, "fade_out": 0.6, "duck": False}
        ],
        "captions": {
            "burn_in": True,
            "items": [
                {"start": 0.2, "end": 1.9, "text": "Portrait *blur-fill* safe area"},
                {"start": 2.1, "end": 3.8, "text": "9:16 *Reel* ready!"}
            ]
        }
    }
    (TEST_DIR / "timeline_portrait.json").write_text(json.dumps(timeline_portrait, indent=2), encoding="utf-8")
    print(f"[samples] Generated test media and timelines in {TEST_DIR}")


if __name__ == "__main__":
    main()
