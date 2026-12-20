# TripStudio JSON Timeline Schema (`tools/render.py`)

A reusable, deterministic local rendering specification consumed by `tools/render.py`.
All file paths inside the JSON are resolved relative to the `--base-dir` argument (default: the **TripStudio root** if not provided, or automatically the **project folder** when the timeline lives under `projects/<Name>/...`). If a relative path is not found inside the project folder, `render.py` also falls back to the TripStudio root so shared `assets/...` paths work out of the box (matching `README.md`).

## Exact Invocation

```bash
# Activate environment (optional; render.py auto-discovers tools/bin/ffmpeg)
source tools/env.sh

# Render any timeline JSON (paths resolved relative to --base-dir or auto-detected project dir)
.venv/bin/python tools/render.py <path/to/timeline.json>

# Explicit options
.venv/bin/python tools/render.py projects/BoysTrip/work/timeline.json \
  --base-dir projects/BoysTrip \
  --output projects/BoysTrip/exports/draft.mp4 \
  --preset veryfast \
  --crf 20 \
  --encoder libx264 \
  --dry-run
```

## Top-Level Schema

```json
{
  "name": "BoysTrip_draft",
  "output": "exports/draft.mp4",
  "format": {
    "width": 1920,
    "height": 1080,
    "fps": 30,
    "preset": "landscape"
  },
  "color_grade": "warm_cinematic",
  "loudnorm": {
    "enabled": true,
    "target_i": -14.0,
    "target_tp": -1.0,
    "target_lra": 11.0
  },
  "audio_ducking": {
    "enabled": true,
    "threshold": 0.03,
    "ratio": 6,
    "attack_ms": 20,
    "release_ms": 350,
    "music_under_speech_db": -14.0
  },
  "clips": [],
  "voice": [],
  "music": [],
  "sfx": [],
  "overlays": [],
  "captions": {
    "file": null,
    "style": "trip_default",
    "items": []
  }
}
```

## Field Reference

### `format`
- `width` (int): Output width in pixels (`1920` for landscape, `1080` for portrait reel).
- `height` (int): Output height in pixels (`1080` for landscape, `1920` for portrait reel).
- `fps` (int/float): Target frame rate (default `30`).
- `background` (str): Hex/FFmpeg color for letterboxing or quiet borders (default `#111318`).

### `color_grade` (global or per-clip)
- Presets: `"none"`, `"warm_cinematic"`, `"neutral_punch"`, `"cool_moody"`, `"film_fade"`.
- Or object: `{"lut": "assets/luts/trip.cube"}` or `{"eq": {"contrast": 1.05, "brightness": 0.02, "saturation": 1.12, "gamma": 1.0}}`.

### `clips[]` (sequential main video/photo track)
Each item is either `"type": "video"` or `"type": "photo"` (inferred from extension if omitted).

- `path` (str, required): Path to video or image (supports `.mp4`, `.mov`, `.mkv`, `.webm`, `.jpg`, `.jpeg`, `.png`, `.webp`, `.heic`/`.heif`).
- `type` (`"video"` | `"photo"`): Optional.
- **Video fields**:
  - `in` (float, seconds): Source trim start (default `0.0`).
  - `out` (float, seconds): Source trim end (default source duration).
  - `keep_audio` (bool): Keep original audio track if present (default `true`). Silent clips are handled automatically with generated silence so mixing never fails.
  - `volume_db` (float): Clip audio gain in dB (default `0.0`).
  - `audio_fade_ms` (int): Short anti-pop fade at clip boundaries (default `30`).
  - `is_speech` (bool): Whether this clip's audio triggers music ducking (default `true` when audio is present).
  - `punch_in` (float): Optional static crop zoom factor, e.g. `1.06` for a subtle reaction punch-in.
- **Photo fields**:
  - `duration` (float, seconds): Hold duration (default `3.0`).
  - `zoom_from` (float): Ken Burns start scale (default `1.0`).
  - `zoom_to` (float): Ken Burns end scale (default `1.04`, set equal to `zoom_from` for static).
- **Shared visual fields**:
  - `fit` (`"contain_blur"` | `"contain"` | `"cover"`): How to fit mismatched aspect ratios (default `"contain_blur"` so vertical photos/clips look clean with a quiet blurred background and nobody gets cropped!).
  - `color_grade` (str | dict | null): Overrides global `color_grade` for this clip.
  - `fade_in` (float, seconds): Video fade from black (default `0.0`).
  - `fade_out` (float, seconds): Video fade to black (default `0.0`).

### `voice[]` (voice notes / narration overlay)
- `path` (str, required)
- `start` (float, seconds): Timeline start position.
- `in` / `out` (float, optional): Source trim.
- `volume_db` (float, default `0.0`).
- `fade_in` / `fade_out` (float, default `0.03`).
- Automatically participates in the speech bus for music ducking.

### `music[]` (background music tracks)
- `path` (str, required)
- `start` (float, seconds): Timeline start position (default `0.0`).
- `end` (float, seconds, optional): Timeline end position (default full timeline duration).
- `offset` (float, seconds): Source track start offset (default `0.0`).
- `volume_db` (float, default `-8.0`).
- `fade_in` (float, seconds, default `1.0`).
- `fade_out` (float, seconds, default `1.5`).
- `loop` (bool, default `false`): Loop track if shorter than `[start, end]`.
- `duck` (bool, default `true`): Apply sidechain ducking when speech/voice is present.

### `sfx[]` (short sound effects)
- `path` (str, required)
- `start` (float, seconds): Timeline start position.
- `volume_db` (float, default `-4.0`).
- `fade_in` / `fade_out` (float, default `0.01`).

### `overlays[]` (stickers, PNG/SVG graphics, motion-graphics MP4/WebM)
- `path` (str, required): `.png`, `.svg`, `.webp`, `.jpg`, `.mp4`, `.mov`, `.webm`.
- `start` (float, seconds): Timeline start.
- `end` (float, seconds): Timeline end.
- `x` (str | int): FFmpeg overlay X expression or pixels (e.g., `"(W-w)/2"`, `120`, `"W-w-80"`). Default `"(W-w)/2"`.
- `y` (str | int): FFmpeg overlay Y expression or pixels (default `"(H-h)/2"`).
- `width` (int, optional): Resize width in pixels (keeps aspect ratio if `height` omitted).
- `height` (int, optional): Resize height in pixels.
- `opacity` (float, `0.0..1.0`, default `1.0`).
- `fade_in` (float, seconds, default `0.15`).
- `fade_out` (float, seconds, default `0.15`).
- `loop` (bool, default `false`): Loop video overlay if shorter than `end - start`.
- `chroma_key` (dict, optional): `{"color": "0x00FF00", "similarity": 0.15, "blend": 0.08}` for green/black-screen motion clips.
- `blend_screen` (bool, default `false`): For black-background motion overlays (like particles/light leaks).

### `captions`
Supports either:
- `file` (str): Existing `.srt` or `.ass` file to burn in.
- `items` (list): Inline timed captions used to auto-generate both `<output>.srt` and `<output>.ass`! Each item:
  ```json
  {
    "start": 0.5,
    "end": 2.8,
    "text": "Bhai, bas *paanch* minute!",
    "highlight_color": "#FFDA46"
  }
  ```
  Words wrapped in `*asterisks*` are rendered in yellow emphasis (`#FFDA46`) against bold white text with a dark outline, matching `styles/guide.md`.
- `style`: `"trip_default"` (bold white + dark outline + yellow highlight, bottom-safe margin adapted for landscape or portrait `22%` bottom clearance).
- `burn_in` (bool, default `true`): Set `false` to export `.srt` only without burning onto video.

## Example Timelines

See tested examples generated during setup:
- Landscape (1920x1080): [tools/test/timeline_landscape.json](test/timeline_landscape.json)
- Portrait (1080x1920): [tools/test/timeline_portrait.json](test/timeline_portrait.json)
