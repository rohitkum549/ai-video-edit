# TripStudio Setup Verification Report

**Date:** 2026-12-19  
**Workspace:** `/home/rohit/Desktop/ai-video-edit`  
**Personal media touched:** None (`projects/` was left untouched per setup-only rule)

---

## 1. Detected Hardware & Optimization Profile

Stored in [tools/hardware.json](hardware.json) and applied by [tools/env.sh](env.sh).

| Component | Detected |
| --- | --- |
| OS | Ubuntu 26.04.1 LTS (Resolute Raccoon), `x86_64` |
| CPU | Intel Core i5-8350U @ 1.70GHz (4 cores / 8 threads) |
| Memory | 7.6 GiB RAM (~1.5 GiB available during setup), 7.5 GiB swap |
| Disk free | 99 GiB on `/home` (`/dev/sda3`) |
| GPU | Intel UHD Graphics 620 (Kaby Lake-R GT2) — `/dev/dri/renderD128` present, no CUDA/ROCm |
| Existing Chrome | Google Chrome `157.0.8103.38` (`/usr/bin/google-chrome`) |
| Existing Node | System `v25.9.0`, nvm LTS `v24.18.0` (preferred by `tools/env.sh`) |
| Existing Python | System `3.14.4`, `uv` `0.12.7`, CPython `3.12.14` (used for `.venv`) |

### Performance Tuning Applied
- **CPU-only PyTorch** (`2.16.0+cpu`) — avoids multi-GB CUDA bloat on Intel UHD 620.
- **Whisper `base` multilingual** (`139 MiB`, `fp16=False`, `device=cpu`) — safe for 7.6 GiB RAM (`small` can be requested via `--model small` when RAM allows).
- **FFmpeg default encoder:** `libx264` (`veryfast` / `ultrafast`, CRF 20, `threads=4`) with two-stage per-segment rendering to keep peak RAM low.
- **Optional hardware encoder:** `h264_vaapi` (Intel UHD 620) **verified working** via `--encoder h264_vaapi`.
- **Remotion / HyperFrames concurrency:** `1` worker to prevent memory thrashing.

---

## 2. Installed vs. Tested Matrix

No `sudo` or system-wide package changes were made. All tools are project-local (except `ffmpeg`/`ffprobe` symlinks in `~/.local/bin/` so `tools/trip.py` finds `ffprobe` on `PATH`).

| Component | Version | Source & Location | Size | Status |
| --- | --- | --- | --- | --- |
| FFmpeg & ffprobe | `N-130238-gbd505dec27-20261218` (GPL static) | `FFmpeg-Builds/FFmpeg-Builds` (linked from ffmpeg.org) → `tools/bin/` + `~/.local/bin/` symlinks | ~62 MB tarball | **Installed & Tested** (`libx264`, `libx265`, `h264_vaapi`, `aac`, `libass`/`subtitles`, `drawtext`, `loudnorm`, `sidechaincompress`, `lut3d`, `librsvg`) |
| Python virtualenv | CPython `3.12.14` | `uv venv` → `.venv/` | locked in `tools/requirements-lock.txt` (47 pkgs) | **Installed & Tested** |
| PyTorch (CPU) | `2.16.0+cpu` | `https://download.pytorch.org/whl/cpu` | 212.7 MiB wheel | **Installed & Tested** (`cuda: False`) |
| OpenAI Whisper | `20250625` (`base.pt` multilingual) | Official `openai-whisper` (PyPI) + model cache `~/.cache/whisper/base.pt` | `139 MiB` model | **Installed & Tested** (multilingual model load + `word_timestamps=True` verified: `has_words_field: True`, ~42.8 frames/s on CPU) |
| Pillow | `13.0.0` | PyPI → `.venv/` | 6.8 MiB | **Installed & Tested** (JPEG/PNG generation, EXIF transpose) |
| pillow-heif | `1.9.0` | PyPI → `.venv/` | 5.5 MiB | **Installed & Tested** (HEIC encode + decode + convert to JPEG) |
| Librosa | `1.0.1` | PyPI → `.venv/` | + scipy/numba deps | **Installed & Tested** (`117.45 BPM`, `18 beats` on 120 BPM synthetic 10s track) |
| PySceneDetect | `0.7.4` (+ `opencv-python-headless 5.1.0.95`) | PyPI → `.venv/` | 60.8 MiB headless CV | **Installed & Tested** (detected exact 3×2.0s cuts) |
| Node.js LTS | `v24.18.0` (`npm 11.16.0`) | Reused existing `~/.nvm/versions/node/v24.18.0` | existing | **Installed & Tested** |
| Remotion | `4.0.550` (`@remotion/cli`, `bundler`, `renderer`) | npm → `tools/remotion/` (`package-lock.json`) | 244 pkgs | **Installed & Tested** (`TripTitle` 1920×1080, 30 fps, 30 frames / 1.000s, `187.7 kB`, reused `/usr/bin/google-chrome`) |
| HyperFrames | `0.10.49` | npm → `tools/hyperframes/` (`package-lock.json`) | 78 pkgs + headless browser | **Installed & Tested** (`motion.mp4` 1280×720, 30 fps, 60 frames / 2.000s, `150.3 kB`, rendered in 13.2s; telemetry disabled) |
| `browser-use/video-use` | Inspected (`main`) | `https://github.com/browser-use/video-use` | Not installed | **Skipped (incompatible with local-only rule)** — see Section 3 |

---

## 3. `video-use` Compatibility Assessment

Inspected `https://github.com/browser-use/video-use`:
- `helpers/transcribe.py` exclusively sends extracted mono 16kHz audio to `https://api.elevenlabs.io/v1/speech-to-text` using a paid `ELEVENLABS_API_KEY`.
- `prompts/01-setup.txt` explicitly states: *"Never upload personal media or use paid APIs. Only integrate if supported by this Antigravity build and compatible with local processing. Otherwise record why and use the supplied workflow."*
- **Decision:** Do **not** install `video-use` or symlink it into global agent skills. Use TripStudio's supplied local workflow + local OpenAI Whisper (`tools/analyze.py`) + local FFmpeg pipeline (`tools/render.py`) instead.

---

## 4. Reusable Local Pipeline & Helpers

- **[tools/env.sh](env.sh)** — activates `.venv`, prepends `tools/bin` and Node LTS `v24.18.0` to `PATH`, sets RAM-safe defaults.
- **[tools/render.py](render.py)** — reusable two-stage local JSON timeline renderer. Supports:
  - Trimmed video with original sound (+ automatic 30ms anti-pop fades) and silent clips (`anullsrc` auto-padding)
  - Photographs (including `.heic`/`.heif`) with optional Ken Burns zoom & `contain_blur` / `contain` / `cover` framing
  - Cinematic color grading presets (`warm_cinematic`, `neutral_punch`, `cool_moody`, `film_fade`), custom `eq`, or `.cube` 3D LUTs
  - Background music with offsets, looping, fades, and automatic `sidechaincompress` ducking under speech/voice notes
  - Sound effects (`sfx[]`) and voice notes (`voice[]`)
  - Overlays: PNG, SVG (preserves `viewBox` aspect ratio via `librsvg`), WebP, and motion-graphics MP4/WebM (from Remotion or HyperFrames; supports opacity, fades, chroma key, screen blend)
  - Captions: SRT/ASS burn-in via `libass` or inline items auto-exporting `.srt` + `.ass` with bold white text, dark outline, `*yellow*` emphasis, and landscape/portrait safe areas
  - Landscape (`1920x1080`) or Portrait (`1080x1920`) export + EBU R128 `loudnorm` (`-14 LUFS`, `-1 dBTP`) + `ffprobe` self-check
- **[tools/timeline_schema.md](timeline_schema.md)** — full JSON schema documentation and CLI invocation examples.
- **[tools/analyze.py](analyze.py)** — local wrappers for Whisper (`transcribe`), Librosa (`beats`), PySceneDetect (`scenes`), and Pillow/HEIF (`photo`).
- **[tools/remotion/](remotion/)** — TypeScript Remotion project with reusable `TripTitle` and `TripTitlePortrait` compositions (use **one** compositor per edit).
- **[tools/hyperframes/](hyperframes/)** — separate HTML/CSS/JS motion-graphics project (use **one** compositor per edit).

---

## 5. Verified Test Commands & Outputs

All tests ran exclusively on synthetic media generated by [tools/test/generate_samples.py](test/generate_samples.py).

```bash
source tools/env.sh

# 1. Generate synthetic media & test timelines
.venv/bin/python tools/test/generate_samples.py

# 2. Analysis helpers
.venv/bin/python tools/analyze.py beats tools/test/media/sample_music.wav --output tools/test/out/beats.json
.venv/bin/python tools/analyze.py scenes tools/test/media/clip_multiscene.mp4 --output tools/test/out/scenes.json
.venv/bin/python tools/analyze.py photo tools/test/media/sample_photo.heic --convert-to tools/test/out/heic_converted.jpg

# 3. Reusable JSON timeline renders (landscape + portrait + optional VAAPI)
.venv/bin/python tools/render.py tools/test/timeline_landscape.json
.venv/bin/python tools/render.py tools/test/timeline_portrait.json
.venv/bin/python tools/render.py tools/test/timeline_portrait.json --encoder h264_vaapi --output tools/test/out/sample_portrait_vaapi.mp4

# 4. Remotion 1s title card (reuses /usr/bin/google-chrome)
(cd tools/remotion && npx remotion render src/index.ts TripTitle out/title.mp4 --concurrency=1 --browser-executable=/usr/bin/google-chrome)

# 5. HyperFrames 2s HTML motion render
(cd tools/hyperframes && npx hyperframes render --output out/motion.mp4 --fps 30 --workers 1)
```

| Output File | Video Stream | Audio Stream | Duration / Size | Verified |
| --- | --- | --- | --- | --- |
| `tools/test/out/sample_landscape.mp4` | H.264 `1280x720`, `30/1 fps`, 210 frames | AAC `48000 Hz`, 2ch (`-13.9 LUFS`) | `7.00s` / `1.12 MB` | `ffprobe` + visual frame check (trimmed clip, silent clip, Ken Burns photo, SVG arrow, yellow-highlight captions) |
| `tools/test/out/sample_portrait.mp4` | H.264 `720x1280`, `30/1 fps` | AAC `48000 Hz`, 2ch | `4.01s` / `0.21 MB` | `ffprobe` + visual frame check (blur-fill landscape-to-portrait + safe-area captions) |
| `tools/test/out/sample_portrait_vaapi.mp4` | H.264 (VAAPI) `720x1280`, `30/1 fps`, 120 frames | AAC `48000 Hz`, 2ch | `4.00s` / `0.44 MB` | `ffprobe` (optional HW encoder confirmed) |
| `tools/remotion/out/title.mp4` | H.264 `1920x1080`, `30/1 fps`, 30 frames | — | `1.00s` / `187.7 kB` | `ffprobe` + visual frame check |
| `tools/hyperframes/out/motion.mp4` | H.264 `1280x720`, `30/1 fps`, 60 frames | — | `2.00s` / `150.3 kB` | `ffprobe` + visual frame check |

---

## 6. Issues Encountered & Fixes Applied

1. **Missing `out/` parent dir in `tools/analyze.py`:** Added `out.parent.mkdir(parents=True, exist_ok=True)` in `cmd_beats` and `cmd_scenes`.
2. **PySceneDetect `DeprecationWarning` (`get_seconds()`):** Updated to `s.seconds` / `e.seconds`.
3. **Concat frame-timing shift in `tools/render.py`:** Normalized all segments with `settb=AVTB,setpts=PTS-STARTPTS`, `-r <fps> -fps_mode cfr -video_track_timescale 90000` so exact frame counts match (`210/210` frames at `30/1 fps`).
4. **SVG overlay translucency & aspect ratio in `tools/render.py`:** Preserved SVG `viewBox` aspect ratio during rasterization, removed double-scaling, added `fps=<fps>,settb=AVTB` before `setpts`, and passed `format=auto` to `overlay`. Visual re-check confirmed razor-sharp solid `#FFDA46`.
5. **VAAPI encoder filter graph:** Added automatic `format=nv12,hwupload` when `--encoder h264_vaapi` is requested.
6. **HyperFrames telemetry:** Disabled via `npx hyperframes telemetry disable`.
7. **Slow network / low RAM:** Used CPU-only PyTorch, Whisper `base`, `concurrency=1`, and sequential installs. Whisper `word_timestamps=True` was verified end-to-end (`has_words_field: True`, ~42.8 frames/s on CPU) on non-silent test audio; spoken-language accuracy will be exercised on Rohit's first edit (no `espeak-ng` installed).

---

## 7. Fallback Paths

- If **Remotion** or **HyperFrames** fails on a future machine/edit, use pure FFmpeg motion/titles via `tools/render.py` (`drawtext`, ASS captions, PNG/SVG stickers, Ken Burns zoom).
- If **`h264_vaapi`** fails on any clip format/resolution, omit `--encoder` to fall back to default software `libx264`.
- If **Whisper `small`** runs out of RAM, use `--model base` (default).
- If **`ffmpeg` `librsvg`** fails on a complex SVG, `tools/render.py` falls back to `rsvg-convert` if available (or pre-convert to transparent PNG).
- Keep one compositor per edit (either Remotion **or** HyperFrames for generated graphics clips, composited into `tools/render.py`).

**Setup complete. Ready for `prompts/02-edit.txt` once you add media to `projects/<TripName>/raw/`.**
