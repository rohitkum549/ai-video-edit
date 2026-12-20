#!/usr/bin/env python3
"""Reusable TripStudio local media analysis helpers (Whisper, Librosa, PySceneDetect, Pillow)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_BIN = STUDIO_ROOT / "tools" / "bin"
if LOCAL_BIN.is_dir():
    os.environ["PATH"] = f"{LOCAL_BIN}:{os.environ.get('PATH', '')}"


def cmd_transcribe(args: argparse.Namespace) -> None:
    import whisper

    src = Path(args.input).resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    model_name = args.model or os.environ.get("TRIP_WHISPER_MODEL", "base")
    print(f"[analyze] Loading Whisper '{model_name}' (CPU)...")
    model = whisper.load_model(model_name, device="cpu")
    result = model.transcribe(
        str(src),
        language=args.language or None,
        word_timestamps=True,
        fp16=False,
        verbose=False,
    )
    out_json = out_dir / f"{src.stem}.whisper.json"
    out_json.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    # Export SRT alongside JSON
    def fmt_ts(sec: float) -> str:
        ms = max(0, int(round(sec * 1000)))
        h, r = divmod(ms, 3600_000)
        m, r = divmod(r, 60_000)
        s, ms = divmod(r, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    srt_lines = []
    for idx, seg in enumerate(result.get("segments", []), start=1):
        srt_lines.append(f"{idx}\n{fmt_ts(seg['start'])} --> {fmt_ts(seg['end'])}\n{seg['text'].strip()}\n")
    out_srt = out_dir / f"{src.stem}.srt"
    out_srt.write_text("\n".join(srt_lines), encoding="utf-8")
    print(f"[analyze] Saved {out_json} and {out_srt} (lang={result.get('language')}, segments={len(result.get('segments', []))})")


def cmd_beats(args: argparse.Namespace) -> None:
    import librosa
    import numpy as np

    src = Path(args.input).resolve()
    y, sr = librosa.load(str(src), sr=22050, mono=True)
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    beat_times = librosa.frames_to_time(beat_frames, sr=sr)
    tempo_val = float(np.atleast_1d(tempo)[0])
    payload = {
        "file": src.name,
        "duration_s": round(float(len(y) / sr), 3),
        "sample_rate": sr,
        "tempo_bpm": round(tempo_val, 2),
        "beat_count": int(len(beat_times)),
        "beat_times_s": [round(float(t), 3) for t in beat_times],
    }
    out = Path(args.output).resolve() if args.output else src.with_suffix(".beats.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"[analyze] Beats saved: {out} (bpm={payload['tempo_bpm']}, beats={payload['beat_count']})")


def cmd_scenes(args: argparse.Namespace) -> None:
    from scenedetect import open_video, SceneManager
    from scenedetect.detectors import ContentDetector

    src = Path(args.input).resolve()
    video = open_video(str(src))
    manager = SceneManager()
    manager.add_detector(ContentDetector(threshold=args.threshold))
    manager.detect_scenes(video)
    scenes = manager.get_scene_list()
    payload = {
        "file": src.name,
        "threshold": args.threshold,
        "scene_count": len(scenes),
        "scenes": [
            {"index": i, "start_s": round(s.seconds, 3), "end_s": round(e.seconds, 3)}
            for i, (s, e) in enumerate(scenes)
        ],
    }
    out = Path(args.output).resolve() if args.output else src.with_suffix(".scenes.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"[analyze] Scenes saved: {out} (scenes={len(scenes)})")


def cmd_photo(args: argparse.Namespace) -> None:
    from PIL import Image, ImageOps
    import pillow_heif

    pillow_heif.register_heif_opener()
    src = Path(args.input).resolve()
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        info = {"file": src.name, "format": im.format, "mode": im.mode, "width": im.width, "height": im.height}
        if args.convert_to:
            dst = Path(args.convert_to).resolve()
            dst.parent.mkdir(parents=True, exist_ok=True)
            im.convert("RGB").save(dst)
            info["converted_to"] = str(dst)
    print(json.dumps(info, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="TripStudio local AI media analysis helper.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_tr = sub.add_parser("transcribe", help="Transcribe audio/video with local Whisper + word timestamps.")
    p_tr.add_argument("input")
    p_tr.add_argument("--model", default="base")
    p_tr.add_argument("--language", default="")
    p_tr.add_argument("--out-dir")
    p_tr.set_defaults(func=cmd_transcribe)

    p_bt = sub.add_parser("beats", help="Extract tempo and beat timestamps with Librosa.")
    p_bt.add_argument("input")
    p_bt.add_argument("--output")
    p_bt.set_defaults(func=cmd_beats)

    p_sc = sub.add_parser("scenes", help="Detect shot boundaries with PySceneDetect.")
    p_sc.add_argument("input")
    p_sc.add_argument("--threshold", type=float, default=27.0)
    p_sc.add_argument("--output")
    p_sc.set_defaults(func=cmd_scenes)

    p_ph = sub.add_parser("photo", help="Inspect or convert a photo (including HEIC/HEIF).")
    p_ph.add_argument("input")
    p_ph.add_argument("--convert-to")
    p_ph.set_defaults(func=cmd_photo)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
