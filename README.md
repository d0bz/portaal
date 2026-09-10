# 🌀 Portaal — Psychedelic Mandala with Kinect Gesture Control

A real-time GPU-rendered psychedelic mandala visualiser with **Xbox Kinect v1 gesture control**.  
Everything runs in a single browser tab — no build step, no install beyond Python deps.

![WebGL](https://img.shields.io/badge/WebGL-1.0-brightgreen) ![Python](https://img.shields.io/badge/Python-3.10%2B-blue) ![License](https://img.shields.io/badge/license-MIT-purple)

---

## 📁 Files

| File | Purpose |
|---|---|
| `start.sh` | 🚀 All-in-one launcher (auto-downloads model, starts server & opens browser) |
| `mandala.html` | Full application — open in any modern browser |
| `kinect_server.py` | Python WebSocket bridge (Kinect ↔ browser) |
| `requirements.txt` | Python dependencies |
| `Dockerfile` | Containerized setup |
| `README.md` | This file |

---

## ⚡ Quickest Start (Recommended)

Just run the all-in-one launcher:

```bash
./start.sh
```

It will automatically:
1. Verify Python dependencies (`requirements.txt`).
2. Download the MediaPipe pose model if missing.
3. Detect if an Xbox Kinect v1 is plugged in via USB (falls back to simulation if not).
4. Launch the WebSocket server and open `mandala.html` in your browser.

---

## 🐳 Docker Quick Start

```bash
# Run simulation mode
docker compose up
# Or with docker directly:
docker run -p 8765:8765 portaal
```

---

## ⚡ Manual Quick Start — no Kinect needed

```bash
pip install -r requirements.txt
python3 kinect_server.py --simulate
```

Then open `mandala.html` in your browser. It auto-connects to `ws://localhost:8765`.

---

## 🔴 Kinect v1 Setup (Linux, dark room)

The server uses **libfreenect** (USB driver) + **MediaPipe Pose** (skeleton detection).  
No OpenNI2/NiTE2 required.

### 1 — System dependencies

```bash
sudo apt install libfreenect-dev freenect
```

> **USB permissions** — add yourself to the `plugdev` group so you don't need sudo:
> ```bash
> sudo adduser $USER plugdev
> # log out and back in, then verify:
> freenect-glview
> ```

### 2 — Python dependencies

```bash
pip install "websockets>=11" mediapipe opencv-python
```

### 3 — Download MediaPipe pose model

```bash
# Lite model (~5 MB, recommended — fast, good accuracy)
curl -L "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task" \
     -o pose_landmarker_lite.task

# Optional: full model (~9 MB, more accurate but slower)
curl -L "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task" \
     -o pose_landmarker.task
```

### 4 — Run

```bash
# Terminal 1 — start the Kinect server
python3 kinect_server.py

# Terminal 2 — open the visualiser
xdg-open mandala.html
```

Stand **1.5 – 2.5 metres** from the sensor with your **full body visible**.

---

## 🛠 Server flags

```
python3 kinect_server.py [options]

Camera modes (default: --ir):
  --ir          IR camera — works in total darkness (recommended)
  --color       RGB color camera — needs ambient light
  --depth       Depth map — works in darkness, lower accuracy

Model:
  (default)     pose_landmarker_lite.task — fast, ~5 MB
  --full        pose_landmarker.task — more accurate, ~9 MB, slower

Image:
  --mirror      Flip image horizontally (try if left/right gestures are swapped)

Motor:
  --tilt DEG    Tilt the Kinect motor up/down (-27..+27 degrees)
                Use +20 if the camera is on the floor pointing upward
                Motor returns to 0° automatically on shutdown

Server:
  --port PORT   WebSocket port (default: 8765)
  --fps FPS     Target frames per second (default: 20)
  --simulate    Animated fake skeleton — no Kinect required
```

### Common setups

```bash
# Dark room, camera on floor tilted up
python3 kinect_server.py --tilt 20

# Dark room, full-accuracy model
python3 kinect_server.py --full --tilt 20

# Lit room (color camera gives better MediaPipe accuracy)
python3 kinect_server.py --color

# If left/right gestures appear swapped
python3 kinect_server.py --mirror

# Test without a Kinect
python3 kinect_server.py --simulate
```

---

## 📐 Placement guide

| Distance | Result |
|---|---|
| < 1.0 m | ❌ Too close — depth invalid, body cut off |
| 1.0 – 1.5 m | ⚠️ Close — legs may be cut off |
| **1.5 – 2.5 m** | ✅ **Sweet spot — full body, best detection** |
| 2.5 – 3.5 m | ✅ Still works, smaller in frame |
| > 3.5 m | ⚠️ Marginal accuracy |

**Camera height:** ~1.2–1.5 m (chest level) is ideal.  
If on the floor, use `--tilt 20` to aim the camera upward.

---

## 🎮 Gesture controls

| Gesture | Action |
|---|---|
| ✋ **Right hand** raised above shoulder | Cycle to next mandala mode |
| 🖐 **Left hand** raised and held | Control animation speed (height = speed) |
| 🙌 **Both hands** raised and held | Control zoom (height = zoom level) |

Detection threshold: hand must be **10 cm above shoulder** level.  
Mode-change debounce: **1.2 s** between consecutive right-hand triggers.

---

## 🖥 Manual UI controls

| Control | Action |
|---|---|
| Mode buttons (Lotus / Crystal / Vortex / Fractal / Cosmic) | Switch shader |
| Speed / Symmetry / Zoom / Hue Shift sliders | Manual parameter control |
| `H` key | Toggle HUD (clean for streaming / installation) |
| `F` key or ⛶ button | Fullscreen |

---

## 🔌 Architecture

```
Xbox 360 Kinect v1 (USB)
        │
        ▼
libfreenect sync API  (USB driver, ctypes)
        │
        ├── IR camera (640×480 greyscale) ──┐
        └── Depth stream (640×480 11-bit) ──┤
                                             ▼
                              Preprocessing pipeline:
                              1. depth mask → remove background
                              2. Gaussian blur → remove IR speckle
                              3. CLAHE → local contrast boost
                                             │
                                             ▼
                               MediaPipe PoseLandmarker
                               (world-space skeleton, 15 joints)
                                             │
                              Confidence-weighted EMA smoothing
                              + 2-second skeleton persistence
                                             │
                                             ▼
kinect_server.py  WebSocket server (asyncio + thread pool)
        │
        │  ws://localhost:8765  JSON @ 20 fps
        ▼
mandala.html  (Chrome / Firefox)
        │
        ▼
WebGL Fragment Shader — renders at native screen resolution @ 60 fps
```

### WebSocket message format

```json
{
  "tracked": true,
  "right_raised": false,
  "left_raised": true,
  "both_raised": false,
  "mode_change": false,
  "speed_ratio": 0.72,
  "zoom_ratio": 0.5,
  "joints": {
    "HEAD":          { "x":  0.01, "y":  1.70 },
    "NECK":          { "x":  0.00, "y":  1.50 },
    "LEFT_SHOULDER": { "x": -0.22, "y":  1.45 },
    "LEFT_HAND":     { "x": -0.30, "y":  1.55 },
    "RIGHT_HAND":    { "x":  0.30, "y":  1.05 },
    "..."
  }
}
```

---

## ❓ Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError: libfreenect_sync` | `sudo apt install libfreenect-dev freenect` |
| `Permission denied` on USB | `sudo adduser $USER plugdev` then log out/in |
| Skeleton flickers / disappears | Stand 1.5–2.5 m away; ensure full body is visible |
| Gestures are L/R swapped | Add `--mirror` flag |
| Pose is inaccurate | Try `--full` for the heavier model; or use `--color` with some light |
| Motor tilt fails | Make sure Kinect is connected with data+power (powered USB hub recommended) |
| Kinect badge shows "offline" in browser | Start `kinect_server.py` before opening `mandala.html` |
| Port 8765 in use | `fuser -k 8765/tcp` |
| Low FPS in browser | Use Chrome; close other GPU-heavy apps |

---

## 📄 License

MIT — do whatever you like with it.
