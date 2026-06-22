#!/usr/bin/env python3
"""
Kinect v1 → WebSocket Bridge for Mandala Kaleidoscope
======================================================
Reads skeleton joints from Kinect v1 via OpenNI2 + NiTE2,
detects gestures, and streams them to the browser via WebSocket.

Usage:
  python kinect_server.py             # real Kinect
  python kinect_server.py --simulate  # simulated skeleton for testing

Requirements (see SETUP.md):
  pip install "websockets>=11" openni2
  (+ libfreenect, OpenNI2, NiTE2 system libraries)

Compatible with websockets 11.x – 15.x
"""

import asyncio
import json
import math
import time
import argparse
import random
import sys
import websockets
import websockets.asyncio.server

# ─────────────────────────────────────────────────────
#  Joint index constants (NiTE2 skeleton joint IDs)
# ─────────────────────────────────────────────────────
JOINTS = {
    "HEAD":            0,
    "NECK":            1,
    "LEFT_SHOULDER":   2,
    "RIGHT_SHOULDER":  3,
    "LEFT_ELBOW":      4,
    "RIGHT_ELBOW":     5,
    "LEFT_HAND":       6,
    "RIGHT_HAND":      7,
    "TORSO":           8,
    "LEFT_HIP":        9,
    "RIGHT_HIP":       10,
    "LEFT_KNEE":       11,
    "RIGHT_KNEE":      12,
    "LEFT_FOOT":       13,
    "RIGHT_FOOT":      14,
}

# ─────────────────────────────────────────────────────
#  Gesture config
# ─────────────────────────────────────────────────────
RAISE_THRESHOLD   = 0.10   # hand must be this much ABOVE shoulder (metres) to count as raised
DEBOUNCE_SECS     = 1.2    # min seconds between consecutive same-gesture triggers
SMOOTHING         = 0.15   # exponential smoothing factor for continuous values


# ═════════════════════════════════════════════════════
#  Abstract skeleton provider
# ═════════════════════════════════════════════════════
class SkeletonProvider:
    def get_frame(self):
        """Return a dict with joint positions or None if no user tracked."""
        raise NotImplementedError


# ═════════════════════════════════════════════════════
#  Real Kinect v1 provider (OpenNI2 + NiTE2)
# ═════════════════════════════════════════════════════
class KinectProvider(SkeletonProvider):
    def __init__(self):
        try:
            import openni2
            import nite2
        except ImportError:
            print("[ERROR] openni2 / nite2 Python packages not found.")
            print("        Run:  pip install openni2 nite2")
            print("        And make sure OpenNI2 + NiTE2 .so files are installed.")
            print("        See SETUP.md for full instructions.")
            sys.exit(1)

        self.openni2 = openni2
        self.nite2   = nite2

        openni2.initialize()   # searches LD_LIBRARY_PATH for libOpenNI2.so
        nite2.initialize()

        self.device  = openni2.Device.open_any()
        self.tracker = nite2.UserTracker(self.device)

        print("[Kinect] Initialized OK. Waiting for user to enter frame …")

    def get_frame(self):
        frame = self.tracker.read_frame()
        if frame is None:
            return None

        users = frame.users
        # pick first tracked user
        for user in users:
            if user.is_tracked():
                sk = user.skeleton
                result = {}
                for name, idx in JOINTS.items():
                    j = sk.joints[idx]
                    result[name] = {
                        "x":          j.position.x / 1000.0,   # mm → metres
                        "y":          j.position.y / 1000.0,
                        "z":          j.position.z / 1000.0,
                        "confidence": j.position_confidence,
                    }
                return result
        return None

    def shutdown(self):
        self.nite2.unload()
        self.openni2.unload()


# ═════════════════════════════════════════════════════
#  Simulated skeleton provider (for dev / demo)
# ═════════════════════════════════════════════════════
class SimulatedProvider(SkeletonProvider):
    """
    Generates a lifelike animated skeleton so you can develop and test
    the gesture logic without having the Kinect plugged in.
    Cycles through all gesture combinations automatically.
    """
    CYCLE = [
        ("none",          6.0),
        ("right_raised",  3.0),
        ("none",          2.0),
        ("left_raised",   3.0),
        ("none",          2.0),
        ("both_raised",   4.0),
        ("none",          2.0),
    ]

    def __init__(self):
        self._start    = time.time()
        self._phase    = 0
        self._phase_t  = 0.0
        print("[Simulate] Running in simulation mode — no Kinect required.")
        print("[Simulate] Gesture cycle: none → right → left → both → …")

    def _current_gesture(self):
        elapsed = time.time() - self._start
        acc = 0.0
        total = sum(d for _, d in self.CYCLE)
        t = elapsed % total
        for gesture, duration in self.CYCLE:
            acc += duration
            if t < acc:
                return gesture, (t - (acc - duration)) / duration
        return "none", 0.0

    def get_frame(self):
        gesture, progress = self._current_gesture()
        t = time.time()

        # base skeleton (standing person, Y axis up, units in metres)
        head_y       =  1.70
        neck_y       =  1.55
        shoulder_y   =  1.45
        elbow_y      =  1.20
        hand_y_rest  =  1.05
        torso_y      =  1.10
        hip_y        =  0.90
        knee_y       =  0.50
        foot_y       =  0.05

        # idle sway
        sway = math.sin(t * 0.4) * 0.02

        lh_y = hand_y_rest + sway
        rh_y = hand_y_rest + sway

        # apply gesture target heights (smoothly)
        target_raised = shoulder_y + 0.35

        if gesture == "right_raised":
            rh_y = hand_y_rest + (target_raised - hand_y_rest) * min(progress * 3, 1.0)
        elif gesture == "left_raised":
            lh_y = hand_y_rest + (target_raised - hand_y_rest) * min(progress * 3, 1.0)
        elif gesture == "both_raised":
            rh_y = hand_y_rest + (target_raised - hand_y_rest) * min(progress * 3, 1.0)
            lh_y = hand_y_rest + (target_raised - hand_y_rest) * min(progress * 3, 1.0)

        return {
            "HEAD":           {"x":  0.00 + sway, "y": head_y,      "z": 2.0, "confidence": 1.0},
            "NECK":           {"x":  0.00 + sway, "y": neck_y,      "z": 2.0, "confidence": 1.0},
            "LEFT_SHOULDER":  {"x": -0.22 + sway, "y": shoulder_y,  "z": 2.0, "confidence": 1.0},
            "RIGHT_SHOULDER": {"x":  0.22 + sway, "y": shoulder_y,  "z": 2.0, "confidence": 1.0},
            "LEFT_ELBOW":     {"x": -0.28 + sway, "y": elbow_y,     "z": 2.0, "confidence": 1.0},
            "RIGHT_ELBOW":    {"x":  0.28 + sway, "y": elbow_y,     "z": 2.0, "confidence": 1.0},
            "LEFT_HAND":      {"x": -0.30 + sway, "y": lh_y,        "z": 2.0, "confidence": 1.0},
            "RIGHT_HAND":     {"x":  0.30 + sway, "y": rh_y,        "z": 2.0, "confidence": 1.0},
            "TORSO":          {"x":  0.00 + sway, "y": torso_y,     "z": 2.0, "confidence": 1.0},
            "LEFT_HIP":       {"x": -0.12 + sway, "y": hip_y,       "z": 2.0, "confidence": 1.0},
            "RIGHT_HIP":      {"x":  0.12 + sway, "y": hip_y,       "z": 2.0, "confidence": 1.0},
            "LEFT_KNEE":      {"x": -0.12 + sway, "y": knee_y,      "z": 2.0, "confidence": 1.0},
            "RIGHT_KNEE":     {"x":  0.12 + sway, "y": knee_y,      "z": 2.0, "confidence": 1.0},
            "LEFT_FOOT":      {"x": -0.12 + sway, "y": foot_y,      "z": 2.0, "confidence": 1.0},
            "RIGHT_FOOT":     {"x":  0.12 + sway, "y": foot_y,      "z": 2.0, "confidence": 1.0},
        }


# ═════════════════════════════════════════════════════
#  Gesture detector
# ═════════════════════════════════════════════════════
class GestureDetector:
    def __init__(self):
        self._last_trigger = {}   # gesture_name → timestamp
        self._smooth       = {}   # key → smoothed float

    def _debounce(self, name):
        now = time.time()
        if now - self._last_trigger.get(name, 0) > DEBOUNCE_SECS:
            self._last_trigger[name] = now
            return True
        return False

    def _smooth_val(self, key, value):
        prev = self._smooth.get(key, value)
        smoothed = prev + SMOOTHING * (value - prev)
        self._smooth[key] = smoothed
        return smoothed

    def detect(self, joints):
        """
        Returns a dict describing the current gesture state.
        Continuous values (speed_ratio, zoom_ratio) are smoothed.
        Edge-triggered values (mode_change) fire once per gesture.
        """
        if not joints:
            return None

        lh  = joints.get("LEFT_HAND",       {"y": 0, "confidence": 0})
        rh  = joints.get("RIGHT_HAND",      {"y": 0, "confidence": 0})
        ls  = joints.get("LEFT_SHOULDER",   {"y": 0, "confidence": 0})
        rs  = joints.get("RIGHT_SHOULDER",  {"y": 0, "confidence": 0})
        head= joints.get("HEAD",            {"y": 0, "confidence": 0})
        hip = joints.get("LEFT_HIP",        {"y": 0, "confidence": 0})

        # confidence gate
        confident = (lh["confidence"] > 0.5 and rh["confidence"] > 0.5 and
                     ls["confidence"] > 0.5 and rs["confidence"] > 0.5)
        if not confident:
            return {"tracked": False}

        shoulder_avg_y = (ls["y"] + rs["y"]) / 2.0
        lh_raised = lh["y"] > shoulder_avg_y + RAISE_THRESHOLD
        rh_raised = rh["y"] > shoulder_avg_y + RAISE_THRESHOLD
        both      = lh_raised and rh_raised

        # ── right hand raised → cycle mode (edge trigger) ──
        mode_change = False
        if rh_raised and not both:
            mode_change = self._debounce("right_raised")

        # ── left hand raised → speed ratio (continuous, 0..1) ──
        # Map left hand Y between shoulder and max-reach (head + 0.3m)
        speed_ratio = 0.0
        if lh_raised and not both:
            low  = shoulder_avg_y + RAISE_THRESHOLD
            high = head["y"] + 0.30
            speed_ratio = max(0.0, min(1.0, (lh["y"] - low) / max(high - low, 0.01)))

        # ── both hands raised → zoom ratio (continuous, 0..1) ──
        # Map average hands Y between shoulder and max-reach
        zoom_ratio = 0.5   # neutral
        if both:
            low  = shoulder_avg_y + RAISE_THRESHOLD
            high = head["y"] + 0.30
            avg_y = (lh["y"] + rh["y"]) / 2.0
            zoom_ratio = max(0.0, min(1.0, (avg_y - low) / max(high - low, 0.01)))

        # smooth continuous values
        speed_ratio = self._smooth_val("speed", speed_ratio)
        zoom_ratio  = self._smooth_val("zoom",  zoom_ratio)

        return {
            "tracked":      True,
            "right_raised": rh_raised and not both,
            "left_raised":  lh_raised and not both,
            "both_raised":  both,
            "mode_change":  mode_change,          # true = fire mode cycle in browser
            "speed_ratio":  round(speed_ratio, 4),
            "zoom_ratio":   round(zoom_ratio, 4),
            # raw joint snapshot for skeleton overlay in browser
            "joints": {
                k: {"x": round(v["x"], 4), "y": round(v["y"], 4)}
                for k, v in joints.items()
            },
        }


# ═════════════════════════════════════════════════════
#  WebSocket server
# ═════════════════════════════════════════════════════
clients = set()

async def broadcast(msg):
    if clients:
        data = json.dumps(msg)
        await asyncio.gather(*[c.send(data) for c in clients], return_exceptions=True)

async def handler(ws):
    """websockets v11-15 compatible handler (no path argument)."""
    clients.add(ws)
    addr = getattr(ws, 'remote_address', '?')
    print(f"[WS] Client connected  ({addr}) — total: {len(clients)}")
    try:
        await ws.wait_closed()
    finally:
        clients.discard(ws)
        print(f"[WS] Client disconnected — total: {len(clients)}")

async def kinect_loop(provider, detector, fps=30):
    interval = 1.0 / fps
    print(f"[Loop] Streaming at {fps} fps …")
    while True:
        t0 = time.monotonic()
        joints  = provider.get_frame()
        gesture = detector.detect(joints)
        if gesture:
            await broadcast(gesture)
        elapsed = time.monotonic() - t0
        await asyncio.sleep(max(0, interval - elapsed))

async def main(args):
    if args.simulate:
        provider = SimulatedProvider()
    else:
        provider = KinectProvider()

    detector = GestureDetector()

    host, port = "localhost", args.port
    print(f"[WS] Listening on ws://{host}:{port}")
    print(f"[WS] Open mandala.html in your browser — it will connect automatically.")
    print(f"     Ctrl+C to quit.\n")

    # websockets 15.x uses websockets.asyncio.server.serve
    # websockets 11-14.x uses websockets.serve  — both work with this import:
    serve_fn = getattr(websockets.asyncio.server, 'serve', None) or websockets.serve
    async with serve_fn(handler, host, port):
        await kinect_loop(provider, detector, fps=args.fps)


# ─────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Kinect → WebSocket bridge for Mandala Kaleidoscope")
    parser.add_argument("--simulate", action="store_true",
                        help="Use animated fake skeleton (no Kinect needed)")
    parser.add_argument("--port",    type=int, default=8765,
                        help="WebSocket port (default: 8765)")
    parser.add_argument("--fps",     type=int, default=30,
                        help="Target frames per second (default: 30)")
    args = parser.parse_args()

    try:
        asyncio.run(main(args))
    except KeyboardInterrupt:
        print("\n[Exit] Shutting down.")
