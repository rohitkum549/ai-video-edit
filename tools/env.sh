#!/usr/bin/env bash
# TripStudio reusable environment helper.
# Usage: source tools/env.sh

TRIP_STUDIO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export TRIP_STUDIO_ROOT

# Project-local FFmpeg/ffprobe binaries
if [ -d "$TRIP_STUDIO_ROOT/tools/bin" ]; then
  export PATH="$TRIP_STUDIO_ROOT/tools/bin:$PATH"
fi

# Prefer nvm Node LTS v24 if installed (Remotion/HyperFrames require Node >=22.19)
if [ -d "$HOME/.nvm/versions/node/v24.18.0/bin" ]; then
  export PATH="$HOME/.nvm/versions/node/v24.18.0/bin:$PATH"
fi

# Project-local Python 3.12 virtualenv
if [ -f "$TRIP_STUDIO_ROOT/.venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  source "$TRIP_STUDIO_ROOT/.venv/bin/activate"
fi

# Hardware-tuned defaults for Intel i5-8350U / 7.6 GiB RAM / UHD 620
export TRIP_WHISPER_MODEL="${TRIP_WHISPER_MODEL:-base}"
export TRIP_ENCODER="${TRIP_ENCODER:-libx264}"
export TRIP_X264_PRESET="${TRIP_X264_PRESET:-veryfast}"
export TRIP_REMOTION_CONCURRENCY="${TRIP_REMOTION_CONCURRENCY:-1}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-4}"

echo "TripStudio ready: root=$TRIP_STUDIO_ROOT | python=$(command -v python || true) | ffmpeg=$(command -v ffmpeg || true) | node=$(command -v node || true)"
