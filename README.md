# 🌀 Mandala Kaleidoscope — Psychedelic Flow

A real-time GPU-rendered psychedelic mandala visualiser with optional **Xbox Kinect v1 gesture control**.  
Everything runs in a single browser tab — no install, no build step.

![Mandala Preview](https://img.shields.io/badge/WebGL-1.0-brightgreen) ![Python](https://img.shields.io/badge/Python-3.8%2B-blue) ![License](https://img.shields.io/badge/license-MIT-purple)

---

## 📁 Files

| File | Purpose |
|---|---|
| `mandala.html` | The full application — open in any modern browser |
| `kinect_server.py` | Python WebSocket bridge (Kinect ↔ browser) |
| `requirements.txt` | Python dependencies |
| `SETUP.md` | Detailed Linux Kinect driver install guide |
| `README.md` | This file |

---

## ⚡ Quick Start (no Kinect needed)

### Requirements
- Any modern browser with WebGL support (Chrome, Firefox, Edge)
- Python 3.8+

### Step 1 — Install Python dependency
```bash
pip install websockets
```

### Step 2 — Start the simulation server
```bash
python kinect_server.py --simulate
```

You should see:
```
[Simulate] Running in simulation mode — no Kinect required.
[Simulate] Gesture cycle: none → right → left → both → …
[WS] Listening on ws://localhost:8765
[Loop] Streaming at 30 fps …
```

### Step 3 — Open the visualiser
```bash
# Linux
xdg-open mandala.html

# macOS
open mandala.html

# Windows
start mandala.html
```

Or just drag `mandala.html` into your browser.

> The browser auto-connects to `ws://localhost:8765`.  
> The **Kinect status badge** (top-left) turns purple when gestures are live.

---

## 🎮 Gesture Controls (Kinect or Simulation)

| Gesture | Action | Visual Feedback |
|---|---|---|
| 🖐 **Right hand raised** above shoulder | Cycles to next mandala mode | Purple flash + mode name |
| ✋ **Left hand raised** and held up | Continuous speed wave: fast ↔ slow every 2 s | Pink flash + Speed slider animates |
| 🙌 **Both hands raised** and held up | Zoom pulses in and out every 2.2 s | Green flash + Zoom slider animates |
| ✋ **Hand lowered** | Effect stops, value freezes | — |

**Detection threshold:** hand must be at least 10 cm above shoulder level.  
**Mode change debounce:** 1.2 s between consecutive right-hand triggers.

---

## 🖥 Manual UI Controls

| Control | What it does |
|---|---|
| **Lotus / Crystal / Vortex / Fractal / Cosmic** buttons | Switch shader mode |
| **Speed** slider | Animation playback rate (0.05 → 3.0) |
| **Symmetry** slider | Radial fold count (3 → 24) |
| **Zoom** slider | Pattern zoom level (0.3 → 3.0) |
| **Hue Shift** slider | Rotate the entire colour palette |
| `H` key | Toggle HUD visibility (clean for streaming) |
| `F` key | Toggle fullscreen |
| **⛶** button | Fullscreen |
| **◉** button | Hide/show HUD |

---

## 🎨 Shader Modes

| Mode | Description |
|---|---|
| **Lotus** | Recursive space-folding — organic breathing petals |
| **Crystal** | Mirror-folded geometry with icy prismatic glow lines |
| **Vortex** | Angular-distortion spiral with rotating symmetry |
| **Fractal** | Julia-set escape-time fractal with smooth colouring |
| **Cosmic** | Warped fractal Brownian motion with layered mandala rings |

---

## 🔴 Live Streaming (OBS / Twitch / YouTube)

1. Open `mandala.html` in **Chrome** (best WebGL performance)
2. Press `H` to hide the UI, `F` for fullscreen
3. In **OBS Studio**:
   - Add source → **Window Capture** → select the Chrome window, OR
   - Add source → **Browser Source** → set URL to `file:///absolute/path/to/mandala.html`
   - Set canvas to **1920×1080 @ 60fps**
4. The pattern renders at your screen's native resolution — no loop, no end

---

## 🕹 With a Real Xbox 360 Kinect (Linux)

See **[SETUP.md](SETUP.md)** for the full driver installation guide.

### Summary of what you need:
```
libfreenect        (USB driver)
OpenNI2            (sensor middleware)
NiTE2              (skeleton tracking)
openni2-freenect   (bridge between libfreenect and OpenNI2)
pip install websockets openni2 nite2
```

### Run with real Kinect:
```bash
# Terminal 1
python kinect_server.py

# Terminal 2
xdg-open mandala.html
```

Stand **1.5 – 2.5 metres** from the sensor. The skeleton overlay appears in the bottom-right of the browser.

---

## 🌐 Serving over HTTP (optional)

If you need to share on a local network or use OBS Browser Source with a URL:

```bash
# Terminal 1 — Kinect server
python kinect_server.py --simulate   # or without --simulate for real Kinect

# Terminal 2 — HTTP server
python -m http.server 3000

# Then open:
# http://localhost:3000/mandala.html
# or from another device on your LAN:
# http://YOUR_IP:3000/mandala.html
```

> **Note:** When accessing from a different device, update the WebSocket URL in `mandala.html`  
> (line `const WS_URL = 'ws://localhost:8765'`) to point to the server's IP address.

---

## 🐍 Python Requirements

```
websockets >= 11.0        # WebSocket server (required)
openni2                   # Only needed with real Kinect
nite2                     # Only needed with real Kinect
```

Install:
```bash
pip install -r requirements.txt

# For real Kinect also run:
pip install openni2 nite2
```

---

## 🖥 System Requirements

| Component | Minimum | Recommended |
|---|---|---|
| GPU | Any with WebGL 1.0 | Dedicated GPU (GTX 1060+) |
| Browser | Chrome 80+, Firefox 75+ | Chrome latest |
| Python | 3.8 | 3.10+ |
| OS | Windows / macOS / Linux | Linux (for Kinect) |
| Display | Any | 1920×1080 or higher |

> The internal render buffer dynamically matches your screen's native resolution  
> (including HiDPI/Retina) — it looks crisp at any size and in fullscreen.

---

## 🔌 Architecture

```
Xbox 360 Kinect (USB)
        │
        ▼
libfreenect  ──────────────────────────────┐
        │                                  │
        ▼                                  │
OpenNI2 + NiTE2  (skeleton joints)        │  Real Kinect path
        │                                  │
        ▼                             ─────┘
kinect_server.py   ◄────────────────── --simulate flag (fake skeleton)
        │
        │  WebSocket  ws://localhost:8765
        │  JSON messages @ 30 fps
        ▼
mandala.html  (Chrome / Firefox)
        │
        ▼
WebGL Fragment Shader (GLSL)
Renders at native screen resolution @ 60 fps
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
    "HEAD":          { "x": 0.01, "y": 1.70 },
    "LEFT_HAND":     { "x": -0.30, "y": 1.55 },
    "RIGHT_HAND":    { "x":  0.30, "y": 1.05 },
    "LEFT_SHOULDER": { "x": -0.22, "y": 1.45 },
    ...
  }
}
```

---

## ❓ Troubleshooting

| Problem | Fix |
|---|---|
| Kinect badge shows "offline" | Make sure `kinect_server.py` is running **before** opening the browser |
| Gestures not triggering | Stand 1.5–2.5 m from sensor; ensure good ambient lighting |
| Pattern looks stretched in fullscreen | Resize/reopen — canvas auto-adjusts on `fullscreenchange` |
| `import websockets` fails | `pip install websockets` |
| Port 8765 already in use | `fuser -k 8765/tcp` (Linux) or restart your terminal |
| Low FPS | Close other GPU-heavy apps; use Chrome over Firefox for WebGL |
| Kinect not detected | Try a powered USB hub — Kinect needs ~1 A at 5 V |

---

## 📄 License

MIT — do whatever you like with it. Attribution appreciated but not required.
