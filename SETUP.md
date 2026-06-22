# Kinect v1 Setup Guide — Linux

## Architecture

```
Xbox 360 Kinect (USB)
      │
      ▼
libfreenect  (low-level USB driver)
      │
      ▼
OpenNI2 + NiTE2  (skeleton tracking middleware)
      │
      ▼
kinect_server.py  (Python WebSocket bridge, port 8765)
      │
      ▼ ws://localhost:8765
mandala.html  (Chrome/Firefox, WebGL)
```

---

## Step 1 — Install libfreenect

```bash
sudo apt update
sudo apt install libfreenect-dev freenect libusb-1.0-0-dev
```

**Add udev rules** (so Kinect works without root):
```bash
sudo curl -o /etc/udev/rules.d/51-kinect.rules \
  https://raw.githubusercontent.com/OpenKinect/libfreenect/master/platform/linux/udev/51-kinect.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
```

Plug in your Kinect and test:
```bash
freenect-glview    # should open a depth+color preview window
```

---

## Step 2 — Install OpenNI2

```bash
sudo apt install libopenni2-dev openni2-utils
```

Test:
```bash
NiViewer2    # should show depth camera feed
```

---

## Step 3 — Install NiTE2 (skeleton tracking)

NiTE2 is not on apt. Download from the OpenNI mirror:

```bash
cd ~/Downloads

# 64-bit Linux build (community mirror)
wget https://github.com/occipital/OpenNI2/releases/download/v2.2.0.33/OpenNI-Linux-x64-2.2.0.33.tar.bz2
tar xjf OpenNI-Linux-x64-2.2.0.33.tar.bz2
cd OpenNI-Linux-x64-2.2
sudo ./install.sh
```

NiTE2 (requires free registration at primesense.com — or use community builds):
```bash
# Community NiTE2 for Linux x64:
wget https://github.com/jmendeth/OpenNI2/releases/download/v2.2.0.33-nite/NiTE-Linux-x64-2.2.tar.bz2
tar xjf NiTE-Linux-x64-2.2.tar.bz2
cd NiTE-Linux-x64-2.2
sudo ./install.sh
```

Then add libraries to path:
```bash
echo 'export LD_LIBRARY_PATH=/usr/lib/OpenNI2:$LD_LIBRARY_PATH' >> ~/.bashrc
echo 'export LD_LIBRARY_PATH=/usr/lib/NiTE2:$LD_LIBRARY_PATH'   >> ~/.bashrc
source ~/.bashrc
```

---

## Step 4 — Install Kinect OpenNI2 driver

```bash
# freenect-openni2 bridges libfreenect to OpenNI2
sudo apt install libopenni2-dev
git clone https://github.com/piedar/openni2-freenect
cd openni2-freenect && mkdir build && cd build
cmake .. -DCMAKE_BUILD_TYPE=Release
make -j$(nproc)
sudo cp libFreenectDriver.so /usr/lib/OpenNI2/Drivers/
```

---

## Step 5 — Install Python packages

```bash
cd /home/d0bz/computer/projects/temp/portaal
pip install -r requirements.txt
pip install openni2 nite2
```

---

## Step 6 — Run

### Option A: Real Kinect
```bash
# Terminal 1 — bridge server
python kinect_server.py

# Terminal 2 — open browser
xdg-open mandala.html
```

### Option B: Simulation (no Kinect needed)
```bash
# Terminal 1 — simulated skeleton
python kinect_server.py --simulate

# Terminal 2 — open browser
xdg-open mandala.html
```

The browser will auto-connect to `ws://localhost:8765`.
The **Kinect status badge** (top-left) shows connection state.

---

## Gesture Reference

| Gesture | Action | Visual Feedback |
|---|---|---|
| 🖐 **Right hand raised** | Cycle to next mandala mode | Purple flash + mode name |
| ✋ **Left hand raised** | 2-second speed pulse (hand height = peak speed) | Pink flash + "Speed Pulse" |
| 🙌 **Both hands raised** | Zoom control (hands higher = zoom in) | Green flash + "Zoom Control" |

**Raise threshold:** hand must be 10 cm above shoulder level to register.  
**Mode debounce:** 1.2 seconds between mode changes (prevents rapid cycling).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `freenect-glview` shows nothing | Replug USB, try powered USB hub (Kinect needs ~1A) |
| NiTE2 not finding Kinect | Check `LD_LIBRARY_PATH` includes NiTE2 lib dir |
| Python `import nite2` fails | `pip install nite2` and confirm NiTE2 `.so` is in `LD_LIBRARY_PATH` |
| WS badge shows "offline" | Make sure `kinect_server.py` is running first |
| Gestures not triggering | Stand 1.5–2.5m from sensor; ensure good lighting |
