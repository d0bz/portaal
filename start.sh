#!/usr/bin/env bash
set -e

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

# Ensure local paths and libraries are discoverable
export PATH="$HOME/.local/bin:$PATH"
export LD_LIBRARY_PATH="$DIR/lib:$HOME/.local/lib:$LD_LIBRARY_PATH"

# 1. Ensure Python dependencies are installed
if ! python3 -c "import websockets, mediapipe, cv2, numpy" 2>/dev/null; then
    echo "[Setup] Installing required Python packages from requirements.txt..."
    python3 -m pip install --quiet --upgrade pip 2>/dev/null || true
    python3 -m pip install --quiet -r "$DIR/requirements.txt"
fi

# 2. Ensure MediaPipe pose model exists
if [ ! -f "$DIR/pose_landmarker_lite.task" ] && [ ! -f "$DIR/pose_landmarker.task" ]; then
    echo "[Setup] Downloading MediaPipe pose landmarker model..."
    curl -L --progress-bar "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task" \
         -o "$DIR/pose_landmarker_lite.task"
fi

ARGS=("$@")

# 3. Detect mode / Kinect presence
HAS_MODE=false
for arg in "${ARGS[@]}"; do
    if [[ "$arg" == "--simulate" || "$arg" == "--ir" || "$arg" == "--color" || "$arg" == "--depth" ]]; then
        HAS_MODE=true
        break
    fi
done

if [ "$HAS_MODE" = false ]; then
    if lsusb 2>/dev/null | grep -qiE "045e:02(ae|b0|ad|bf)"; then
        echo "[Portaal] Microsoft Kinect detected via USB. Starting in real sensor mode..."
    else
        echo "[Portaal] No Kinect detected via USB. Starting in simulation mode (--simulate)..."
        echo "          (To force Kinect mode, pass --ir, --color, or --depth)"
        ARGS+=("--simulate")
    fi
fi

# 4. Check for libfreenect if real hardware mode is requested
if [[ " ${ARGS[*]} " != *" --simulate "* ]]; then
    if ! python3 -c "import kinect_server; kinect_server._load_freenect_sync()" 2>/dev/null; then
        echo "[Notice] libfreenect driver not detected."
        if [ "$EUID" -eq 0 ]; then
            echo "[Setup] Installing libfreenect via apt..."
            apt-get update -qq && apt-get install -y -qq libfreenect-dev freenect
        elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
            echo "[Setup] Installing libfreenect via sudo apt..."
            sudo apt-get update -qq && sudo apt-get install -y -qq libfreenect-dev freenect
        else
            echo "[Warning] libfreenect driver not found. Falling back to simulation mode (--simulate)."
            echo "          To install driver on Debian/Ubuntu: sudo apt install libfreenect-dev freenect"
            ARGS+=("--simulate")
        fi
    fi
fi

# 5. Start kinect_server
python3 "$DIR/kinect_server.py" "${ARGS[@]}" &
SERVER_PID=$!

cleanup() {
    echo ""
    echo "[Portaal] Stopping server (PID $SERVER_PID)..."
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
    echo "[Portaal] Stopped."
}
trap cleanup EXIT INT TERM

# Give WebSocket server a moment to start
sleep 1.2

# 6. Open browser
URL="file://$DIR/mandala.html"
echo "[Portaal] Opening $URL in browser..."
if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 &
elif command -v google-chrome >/dev/null 2>&1; then
    google-chrome "$URL" >/dev/null 2>&1 &
elif command -v firefox >/dev/null 2>&1; then
    firefox "$URL" >/dev/null 2>&1 &
fi

echo "[Portaal] Running! Press Ctrl+C to stop."
wait "$SERVER_PID"
