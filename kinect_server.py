#!/usr/bin/env python3
"""
Kinect v1 → WebSocket Bridge for Mandala Kaleidoscope
======================================================
Reads skeleton joints from Kinect v1 via libfreenect (sync API)
+ MediaPipe Pose (Tasks API 0.10+), detects gestures, and streams
them to the browser via WebSocket.

Usage:
  python3 kinect_server.py             # IR camera (default, works in dark)
  python3 kinect_server.py --color     # color camera (needs light)
  python3 kinect_server.py --depth     # depth camera
  python3 kinect_server.py --simulate  # fake skeleton for testing
  python3 kinect_server.py --tilt 20   # tilt motor up 20°
  python3 kinect_server.py --mirror    # flip image L/R
  python3 kinect_server.py --full      # use heavy model (more accurate)

Requirements:
  pip install "websockets>=11" mediapipe opencv-python
  sudo apt install libfreenect-dev freenect

Compatible with websockets 11.x – 15.x
"""

import asyncio
import base64
import json
import math
import time
import argparse
import sys
import os as _os
import websockets

# Path to the saved preprocessing config (machine-specific, not in git)
_CONFIG_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                             'kinect_config.json')

try:
    import websockets.asyncio.server as _ws_asyncio
except ImportError:
    _ws_asyncio = None

# ─────────────────────────────────────────────────────
#  Gesture config
# ─────────────────────────────────────────────────────
RAISE_THRESHOLD = 0.10   # hand must be this much ABOVE shoulder (metres)
DEBOUNCE_SECS   = 1.2    # min seconds between consecutive same-gesture triggers
SMOOTHING       = 0.15   # exponential smoothing factor for continuous values


# ═════════════════════════════════════════════════════
#  Abstract skeleton provider
# ═════════════════════════════════════════════════════
class SkeletonProvider:
    def get_frame(self):
        """Return a dict with joint positions or None if no user tracked."""
        raise NotImplementedError


# ─────────────────────────────────────────────────────
#  MediaPipe landmark index → joint name
#  None = computed from neighbours
# ─────────────────────────────────────────────────────
_MP_LANDMARKS = {
    "HEAD":           0,    # nose
    "NECK":           None, # midpoint of shoulders (computed)
    "LEFT_SHOULDER":  11,
    "RIGHT_SHOULDER": 12,
    "LEFT_ELBOW":     13,
    "RIGHT_ELBOW":    14,
    "LEFT_HAND":      15,   # left wrist
    "RIGHT_HAND":     16,   # right wrist
    "TORSO":          None, # midpoint of hips (computed)
    "LEFT_HIP":       23,
    "RIGHT_HIP":      24,
    "LEFT_KNEE":      25,
    "RIGHT_KNEE":     26,
    "LEFT_FOOT":      27,   # left ankle
    "RIGHT_FOOT":     28,   # right ankle
}


# ─────────────────────────────────────────────────────
#  libfreenect sync wrapper (ctypes)
# ─────────────────────────────────────────────────────
def _load_freenect_sync():
    """Returns an object with .get_video(), .get_ir(), .get_depth(),
       .set_tilt(), and .shutdown()."""
    import ctypes, ctypes.util, numpy as np

    lib_name = ctypes.util.find_library("freenect_sync") or "libfreenect_sync.so"
    try:
        lib = ctypes.CDLL(lib_name)
    except OSError:
        user_base = _os.path.expanduser("~/.local/lib/libfreenect.so.0.5")
        user_sync = _os.path.expanduser("~/.local/lib/libfreenect_sync.so")
        local_base = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "lib", "libfreenect.so.0.5")
        local_sync = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "lib", "libfreenect_sync.so")
        if _os.path.exists(local_sync):
            if _os.path.exists(local_base):
                ctypes.CDLL(local_base, mode=ctypes.RTLD_GLOBAL)
            lib = ctypes.CDLL(local_sync)
        elif _os.path.exists(user_sync):
            if _os.path.exists(user_base):
                ctypes.CDLL(user_base, mode=ctypes.RTLD_GLOBAL)
            lib = ctypes.CDLL(user_sync)
        else:
            raise

    lib.freenect_sync_get_video.restype  = ctypes.c_int
    lib.freenect_sync_get_video.argtypes = [
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_int, ctypes.c_int,
    ]
    lib.freenect_sync_get_depth.restype  = ctypes.c_int
    lib.freenect_sync_get_depth.argtypes = [
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_int, ctypes.c_int,
    ]
    lib.freenect_sync_stop.restype  = None
    lib.freenect_sync_stop.argtypes = []
    # sync API takes int degrees (NOT double like the main API)
    lib.freenect_sync_set_tilt_degs.restype  = ctypes.c_int
    lib.freenect_sync_set_tilt_degs.argtypes = [ctypes.c_int, ctypes.c_int]

    FREENECT_VIDEO_RGB     = 0
    FREENECT_VIDEO_IR_8BIT = 2   # 640×480 greyscale IR – works in darkness
    FREENECT_DEPTH_11BIT   = 0
    WIDTH, HEIGHT = 640, 480

    class _FreenectSync:
        def get_video(self):
            """640×480 RGB uint8 array or None."""
            buf, ts = ctypes.c_void_p(), ctypes.c_uint32()
            ret = lib.freenect_sync_get_video(
                ctypes.byref(buf), ctypes.byref(ts), 0, FREENECT_VIDEO_RGB)
            if ret != 0 or not buf.value:
                return None
            return np.frombuffer(
                (ctypes.c_uint8 * (WIDTH * HEIGHT * 3)).from_address(buf.value),
                dtype=np.uint8).reshape((HEIGHT, WIDTH, 3)).copy()

        def get_ir(self):
            """640×480 3-channel greyscale from IR camera. Works in darkness."""
            buf, ts = ctypes.c_void_p(), ctypes.c_uint32()
            ret = lib.freenect_sync_get_video(
                ctypes.byref(buf), ctypes.byref(ts), 0, FREENECT_VIDEO_IR_8BIT)
            if ret != 0 or not buf.value:
                return None
            gray = np.frombuffer(
                (ctypes.c_uint8 * (WIDTH * HEIGHT)).from_address(buf.value),
                dtype=np.uint8).reshape((HEIGHT, WIDTH)).copy()
            return np.stack([gray, gray, gray], axis=2)

        def get_depth(self):
            """640×480 3-channel uint8 near=bright depth image."""
            buf, ts = ctypes.c_void_p(), ctypes.c_uint32()
            ret = lib.freenect_sync_get_depth(
                ctypes.byref(buf), ctypes.byref(ts), 0, FREENECT_DEPTH_11BIT)
            if ret != 0 or not buf.value:
                return None
            raw = np.frombuffer(
                (ctypes.c_uint16 * (WIDTH * HEIGHT)).from_address(buf.value),
                dtype=np.uint16).reshape((HEIGHT, WIDTH)).copy()
            valid = (raw > 0) & (raw < 2047)
            norm  = np.zeros((HEIGHT, WIDTH), dtype=np.float32)
            norm[valid] = 1.0 - (raw[valid].astype(np.float32) / 2047.0)
            gray = (np.power(norm, 0.5) * 255).astype(np.uint8)
            return np.stack([gray, gray, gray], axis=2)

        def set_tilt(self, degrees):
            """Tilt motor -27..+27 degrees. Returns True on success."""
            degrees = int(max(-27, min(27, degrees)))
            return lib.freenect_sync_set_tilt_degs(degrees, 0) == 0

        def shutdown(self):
            lib.freenect_sync_stop()

    return _FreenectSync()


# ═════════════════════════════════════════════════════
#  Real Kinect v1 provider (libfreenect + MediaPipe Pose)
# ═════════════════════════════════════════════════════
class KinectProvider(SkeletonProvider):
    """
    Captures frames from the Kinect v1 using libfreenect sync API,
    preprocesses them for dark-room use, runs MediaPipe PoseLandmarker,
    and emits smoothed world-space joint dicts.
    """
    def __init__(self, mode="ir", lite=True, tilt_degrees=0, mirror=False):
        """
        mode:         'ir'    – IR camera (default, works in darkness)
                      'color' – RGB camera (needs ambient light)
                      'depth' – depth map (works in darkness)
        lite:         True  = pose_landmarker_lite.task (~5 MB, faster)
                      False = pose_landmarker.task      (~9 MB, more accurate)
        tilt_degrees: motor tilt -27..+27 (positive = up)
        mirror:       flip image horizontally (try if L/R gestures swapped)
        """
        try:
            import mediapipe as mp
            import cv2
            import numpy as np
        except ImportError:
            print("[ERROR] mediapipe / opencv-python not installed.")
            print("        Run: pip install mediapipe opencv-python")
            sys.exit(1)

        self._cv2       = cv2
        self._np        = np
        self._ts        = 0
        self._mode      = mode
        self._frame_num = 0
        self._mirror    = mirror
        self._tilt      = tilt_degrees
        self._debug     = False   # set by --debug flag after init

        # ── MediaPipe model ──
        _dir = _os.path.dirname(_os.path.abspath(__file__))
        _LITE_URL = ("https://storage.googleapis.com/mediapipe-models/"
                     "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task")
        _FULL_URL = ("https://storage.googleapis.com/mediapipe-models/"
                     "pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task")

        if lite:
            model_path = _os.path.join(_dir, "pose_landmarker_lite.task")
            model_url = _LITE_URL
            if not _os.path.exists(model_path) and _os.path.exists(_os.path.join(_dir, "pose_landmarker.task")):
                model_path = _os.path.join(_dir, "pose_landmarker.task")
        else:
            model_path = _os.path.join(_dir, "pose_landmarker.task")
            model_url = _FULL_URL

        if not _os.path.exists(model_path):
            print(f"[Kinect] Model missing ({_os.path.basename(model_path)}). Downloading automatically...")
            try:
                import urllib.request
                urllib.request.urlretrieve(model_url, model_path)
                print(f"[Kinect] ✓ Downloaded {_os.path.basename(model_path)}")
            except Exception as e:
                print(f"[ERROR] Failed to auto-download MediaPipe model: {e}")
                print(f"        Please run: curl -L '{model_url}' -o '{model_path}'")
                sys.exit(1)

        print(f"[Kinect] Using model: {_os.path.basename(model_path)}")

        BaseOptions        = mp.tasks.BaseOptions
        PoseLandmarker     = mp.tasks.vision.PoseLandmarker
        PoseLandmarkerOpts = mp.tasks.vision.PoseLandmarkerOptions
        VisionRunningMode  = mp.tasks.vision.RunningMode

        opts = PoseLandmarkerOpts(
            base_options=BaseOptions(model_asset_path=model_path),
            running_mode=VisionRunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=0.3,
            min_pose_presence_confidence=0.3,
            min_tracking_confidence=0.3,
            output_segmentation_masks=False,
        )
        self._landmarker   = PoseLandmarker.create_from_options(opts)
        self._mp_image_cls = mp.Image
        self._mp_fmt       = mp.ImageFormat.SRGB

        # ── libfreenect ──
        try:
            self._freenect = _load_freenect_sync()
        except Exception as e:
            print(f"[ERROR] Could not load libfreenect: {e}")
            print("        Run: sudo apt install libfreenect-dev freenect")
            sys.exit(1)

        # Motor tilt at startup
        if tilt_degrees != 0:
            ok        = self._freenect.set_tilt(tilt_degrees)
            direction = "up" if tilt_degrees > 0 else "down"
            status    = "OK" if ok else "failed (motor may not be supported)"
            print(f"[Kinect] Motor tilt {tilt_degrees:+d}° ({direction}): {status}")

        labels = {"ir":    "IR camera (works in darkness)",
                  "color": "color camera (needs light)",
                  "depth": "depth camera (works in darkness)"}
        print(f"[Kinect] Ready — {labels.get(mode, mode)} mode.")
        print(f"[Kinect] Stand 1.5–3 m away, full body in view.")

        # CLAHE for IR contrast enhancement (created once, reused every frame)
        self._clahe_clip  = 3.0
        self._clahe_tile  = 8
        self._clahe       = cv2.createCLAHE(clipLimit=self._clahe_clip,
                                            tileGridSize=(self._clahe_tile, self._clahe_tile))

        # Preprocessing parameters — all tunable live via debug panel
        self._depth_mask_enabled  = True
        self._depth_percentile    = 65     # top N% = person (lower = more inclusive)
        self._depth_min_valid     = 8000   # minimum valid pixels before using mask
        self._bg_fill             = 100    # grey value for masked-out background
        self._dilate_ksize        = 11     # dilation kernel size (px, odd)
        self._dilate_iter         = 2      # dilation iterations
        self._depth_mask_interval = 6      # frames between depth refreshes
        self._blur_enabled        = True
        self._blur_ksize          = 7      # Gaussian blur kernel (px, odd)
        self._clahe_enabled       = True

        # Smoothing / persistence state
        self._smooth_joints     = {}    # EMA-smoothed joints
        self._last_joints_time  = 0.0   # time of last good detection
        self._cached_depth_mask = None  # depth mask, refreshed every N frames
        self._depth_mask_frame  = -99

        # Debug streaming state
        self._dbg_frame  = None   # last frame as JPEG base64 (320×240)
        self._dbg_j2d    = {}     # last 2-D normalized landmarks {name: {x,y}}

        # Auto-load saved config (overrides built-in defaults)
        # CLI --tilt is re-applied afterwards so it always wins.
        saved_tilt = None
        if _os.path.exists(_CONFIG_FILE):
            try:
                with open(_CONFIG_FILE) as _f:
                    _saved = json.load(_f)
                saved_tilt = _saved.pop('tilt', None)   # handle tilt separately
                # apply_config needs freenect to set tilt; pass without tilt first
                if _saved:
                    self.apply_config(_saved)
                print(f"[Config] Loaded saved config from kinect_config.json")
            except Exception as _e:
                print(f"[Config] Could not load kinect_config.json: {_e}")

        # If --tilt was given explicitly it takes priority over saved tilt;
        # otherwise restore the saved tilt angle.
        if tilt_degrees != 0:
            pass   # already applied above in the motor-tilt block
        elif saved_tilt is not None:
            ok = self._freenect.set_tilt(int(saved_tilt))
            self._tilt = int(saved_tilt)
            print(f"[Config] Restored saved tilt {saved_tilt:+.0f}° {'OK' if ok else '(motor unsupported)'}")

    # ── IR preprocessing pipeline ──────────────────
    def _preprocess_ir(self, ir_frame):
        """
        All steps are controlled by live-tunable instance variables so
        the debug panel can adjust them without restarting.
        1. Optional mirror flip.
        2. Depth-based background removal (cached every _depth_mask_interval frames).
        3. Gaussian blur — removes IR speckle noise.
        4. CLAHE         — boosts local contrast between body parts.
        """
        gray = ir_frame[:, :, 0].copy()

        if self._mirror:
            gray = gray[:, ::-1]

        # Step 1: depth mask (cached, refreshed every _depth_mask_interval frames)
        if self._depth_mask_enabled:
            if (self._frame_num - self._depth_mask_frame) >= self._depth_mask_interval:
                depth = self._freenect.get_depth()
                if depth is not None:
                    dg    = depth[:, :, 0].astype(self._np.float32)
                    valid = dg > 15
                    if valid.sum() > self._depth_min_valid:
                        thresh  = self._np.percentile(dg[valid], self._depth_percentile)
                        mask_u8 = ((dg > thresh) & valid).astype(self._np.uint8) * 255
                        k       = self._dilate_ksize | 1   # ensure odd
                        kernel  = self._np.ones((k, k), self._np.uint8)
                        mask_u8 = self._cv2.dilate(mask_u8, kernel,
                                                   iterations=self._dilate_iter)
                        self._cached_depth_mask = mask_u8 > 0
                self._depth_mask_frame = self._frame_num

            if self._cached_depth_mask is not None:
                gray[~self._cached_depth_mask] = self._bg_fill
        else:
            self._cached_depth_mask = None

        # Step 2: Gaussian blur
        if self._blur_enabled:
            k    = self._blur_ksize | 1
            gray = self._cv2.GaussianBlur(gray, (k, k), 0)

        # Step 3: CLAHE
        if self._clahe_enabled:
            gray = self._clahe.apply(gray)

        return self._np.stack([gray, gray, gray], axis=2)


    def get_frame(self):
        # Capture raw frame
        if self._mode == "ir":
            frame = self._freenect.get_ir()
            if frame is not None:
                frame = self._preprocess_ir(frame)
        elif self._mode == "depth":
            frame = self._freenect.get_depth()
        else:   # color
            frame = self._freenect.get_video()

        # Debug: encode preprocessed frame as small JPEG
        if self._debug and frame is not None:
            small = self._cv2.resize(frame, (320, 240))
            _, buf = self._cv2.imencode(
                '.jpg', small, [self._cv2.IMWRITE_JPEG_QUALITY, 70])
            self._dbg_frame = base64.b64encode(buf).decode('ascii')

        detected_joints = None
        if frame is not None:
            self._ts        += 33   # ~30 fps timestamp in ms
            self._frame_num += 1
            mp_img  = self._mp_image_cls(image_format=self._mp_fmt, data=frame)
            result  = self._landmarker.detect_for_video(mp_img, self._ts)

            if self._frame_num % 90 == 0:
                status = "detected ✓" if result.pose_world_landmarks else "no pose"
                print(f"[Kinect] {self._mode} | frame {self._frame_num} | {status}")

            if result.pose_world_landmarks:
                lm = result.pose_world_landmarks[0]
                detected_joints = {}

                # Direct landmark joints
                for name, idx in _MP_LANDMARKS.items():
                    if idx is None:
                        continue
                    l = lm[idx]
                    detected_joints[name] = {
                        "x":          round( l.x, 4),
                        "y":          round(-l.y, 4),   # flip: up = positive
                        "z":          round( l.z, 4),
                        "confidence": round(getattr(l, "visibility", 1.0), 4),
                    }

                # Computed joints: NECK = midpoint of shoulders
                ls = detected_joints.get("LEFT_SHOULDER")
                rs = detected_joints.get("RIGHT_SHOULDER")
                if ls and rs:
                    detected_joints["NECK"] = {
                        "x":          round((ls["x"] + rs["x"]) / 2, 4),
                        "y":          round((ls["y"] + rs["y"]) / 2 + 0.05, 4),
                        "z":          round((ls["z"] + rs["z"]) / 2, 4),
                        "confidence": min(ls["confidence"], rs["confidence"]),
                    }

                # Computed joints: TORSO = midpoint of hips
                lh = detected_joints.get("LEFT_HIP")
                rh = detected_joints.get("RIGHT_HIP")
                if lh and rh:
                    detected_joints["TORSO"] = {
                        "x":          round((lh["x"] + rh["x"]) / 2, 4),
                        "y":          round((lh["y"] + rh["y"]) / 2, 4),
                        "z":          round((lh["z"] + rh["z"]) / 2, 4),
                        "confidence": min(lh["confidence"], rh["confidence"]),
                    }

                # Debug: 2-D image-space landmarks (normalized 0-1)
                if self._debug and result.pose_landmarks:
                    lm2d = result.pose_landmarks[0]
                    j2d  = {}
                    for _n, _i in _MP_LANDMARKS.items():
                        if _i is None:
                            continue
                        _l = lm2d[_i]
                        j2d[_n] = {"x": round(_l.x, 4), "y": round(_l.y, 4)}
                    # computed NECK / TORSO in 2-D
                    if "LEFT_SHOULDER" in j2d and "RIGHT_SHOULDER" in j2d:
                        _ls, _rs = j2d["LEFT_SHOULDER"], j2d["RIGHT_SHOULDER"]
                        j2d["NECK"] = {
                            "x": round((_ls["x"]+_rs["x"])/2, 4),
                            "y": round((_ls["y"]+_rs["y"])/2 - 0.03, 4),
                        }
                    if "LEFT_HIP" in j2d and "RIGHT_HIP" in j2d:
                        _lh, _rh = j2d["LEFT_HIP"], j2d["RIGHT_HIP"]
                        j2d["TORSO"] = {
                            "x": round((_lh["x"]+_rh["x"])/2, 4),
                            "y": round((_lh["y"]+_rh["y"])/2, 4),
                        }
                    self._dbg_j2d = j2d
                else:
                    self._dbg_j2d = {}

        now = time.monotonic()

        if detected_joints is not None:
            # Confidence-weighted EMA:
            #   high-confidence joints update quickly (α≈0.35)
            #   low-confidence joints barely move    (α≈0.08)
            # This stops noisy detections from jerking the skeleton.
            if self._smooth_joints:
                for name, j in detected_joints.items():
                    conf  = j["confidence"]
                    alpha = 0.08 + 0.27 * max(0.0, min(1.0, (conf - 0.2) / 0.6))
                    if name in self._smooth_joints:
                        p = self._smooth_joints[name]
                        self._smooth_joints[name] = {
                            "x":          p["x"] + alpha * (j["x"] - p["x"]),
                            "y":          p["y"] + alpha * (j["y"] - p["y"]),
                            "z":          p["z"] + alpha * (j["z"] - p["z"]),
                            "confidence": j["confidence"],
                        }
                    else:
                        self._smooth_joints[name] = j
            else:
                self._smooth_joints = detected_joints
            self._last_joints_time = now
            return self._smooth_joints

        # No detection: hold last known skeleton for up to 2 s
        if self._smooth_joints and (now - self._last_joints_time) < 2.0:
            return self._smooth_joints

        # Truly lost — clear cache
        self._smooth_joints    = {}
        self._last_joints_time = 0.0
        return None

    def shutdown(self):
        self._landmarker.close()
        if self._tilt != 0:
            self._freenect.set_tilt(0)
            print("[Kinect] Motor returned to level (0°).")
        self._freenect.shutdown()

    def save_config(self):
        """Persist current preprocessing params + tilt to kinect_config.json."""
        try:
            with open(_CONFIG_FILE, 'w') as f:
                json.dump(self.get_config(), f, indent=2)
            print(f"[Config] ✓ Saved to kinect_config.json")
            return True
        except Exception as e:
            print(f"[Config] Save failed: {e}")
            return False

    def get_config(self):
        """Return current preprocessing params as a plain dict (for debug panel)."""
        return {
            "depth_mask_enabled":  self._depth_mask_enabled,
            "depth_percentile":    self._depth_percentile,
            "depth_min_valid":     self._depth_min_valid,
            "bg_fill":             self._bg_fill,
            "dilate_ksize":        self._dilate_ksize,
            "dilate_iter":         self._dilate_iter,
            "depth_mask_interval": self._depth_mask_interval,
            "blur_enabled":        self._blur_enabled,
            "blur_ksize":          self._blur_ksize,
            "clahe_enabled":       self._clahe_enabled,
            "clahe_clip":          self._clahe_clip,
            "clahe_tile":          self._clahe_tile,
            "tilt":                self._tilt,
        }

    def apply_config(self, params):
        """Apply live config updates from the debug panel (called from asyncio thread)."""
        cv2, np = self._cv2, self._np
        clahe_dirty = False

        if 'depth_mask_enabled'  in params:
            self._depth_mask_enabled  = bool(params['depth_mask_enabled'])
            self._depth_mask_frame    = -99   # force immediate refresh
        if 'depth_percentile'    in params:
            self._depth_percentile    = float(params['depth_percentile'])
            self._depth_mask_frame    = -99
        if 'depth_min_valid'     in params:
            self._depth_min_valid     = int(params['depth_min_valid'])
            self._depth_mask_frame    = -99
        if 'bg_fill'             in params:
            self._bg_fill             = int(params['bg_fill'])
        if 'dilate_ksize'        in params:
            self._dilate_ksize        = max(1, int(params['dilate_ksize']))
            self._depth_mask_frame    = -99
        if 'dilate_iter'         in params:
            self._dilate_iter         = max(0, int(params['dilate_iter']))
            self._depth_mask_frame    = -99
        if 'depth_mask_interval' in params:
            self._depth_mask_interval = max(1, int(params['depth_mask_interval']))
            self._depth_mask_frame    = -99
        if 'blur_enabled'        in params:
            self._blur_enabled        = bool(params['blur_enabled'])
        if 'blur_ksize'          in params:
            self._blur_ksize          = max(1, int(params['blur_ksize']))
        if 'clahe_enabled'       in params:
            self._clahe_enabled       = bool(params['clahe_enabled'])
        if 'clahe_clip'          in params:
            self._clahe_clip          = float(params['clahe_clip'])
            clahe_dirty               = True
        if 'clahe_tile'          in params:
            self._clahe_tile          = int(params['clahe_tile'])
            clahe_dirty               = True
        if clahe_dirty:
            self._clahe = cv2.createCLAHE(
                clipLimit=self._clahe_clip,
                tileGridSize=(self._clahe_tile, self._clahe_tile))

        if 'tilt' in params:
            degrees = int(max(-27, min(27, params['tilt'])))
            ok      = self._freenect.set_tilt(degrees)
            self._tilt = degrees
            status  = 'OK' if ok else 'failed (motor may not be supported)'
            print(f"[Config] Tilt → {degrees:+d}° {status}")

        print(f"[Config] ✓ {list(params.keys())}")


# ═════════════════════════════════════════════════════
#  Simulated skeleton provider (for dev / demo)
# ═════════════════════════════════════════════════════
class SimulatedProvider(SkeletonProvider):
    """Animated fake skeleton — no Kinect required."""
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
        self._start = time.time()
        print("[Simulate] Running in simulation mode — no Kinect required.")

    def _current_gesture(self):
        elapsed = time.time() - self._start
        total   = sum(d for _, d in self.CYCLE)
        t = elapsed % total
        acc = 0.0
        for gesture, duration in self.CYCLE:
            acc += duration
            if t < acc:
                return gesture, (t - (acc - duration)) / duration
        return "none", 0.0

    def get_frame(self):
        gesture, progress = self._current_gesture()
        t = time.time()
        sway       = math.sin(t * 0.4) * 0.02
        shoulder_y = 1.45
        hand_rest  = 1.05
        target     = shoulder_y + 0.35
        lh_y = rh_y = hand_rest + sway
        if gesture == "right_raised":
            rh_y = hand_rest + (target - hand_rest) * min(progress * 3, 1.0)
        elif gesture == "left_raised":
            lh_y = hand_rest + (target - hand_rest) * min(progress * 3, 1.0)
        elif gesture == "both_raised":
            rh_y = lh_y = hand_rest + (target - hand_rest) * min(progress * 3, 1.0)
        return {
            "HEAD":           {"x":  0.00,        "y": 1.70,      "z": 2.0, "confidence": 1.0},
            "NECK":           {"x":  0.00,        "y": 1.55,      "z": 2.0, "confidence": 1.0},
            "LEFT_SHOULDER":  {"x": -0.22 + sway, "y": shoulder_y,"z": 2.0, "confidence": 1.0},
            "RIGHT_SHOULDER": {"x":  0.22 + sway, "y": shoulder_y,"z": 2.0, "confidence": 1.0},
            "LEFT_ELBOW":     {"x": -0.28 + sway, "y": 1.20,      "z": 2.0, "confidence": 1.0},
            "RIGHT_ELBOW":    {"x":  0.28 + sway, "y": 1.20,      "z": 2.0, "confidence": 1.0},
            "LEFT_HAND":      {"x": -0.30 + sway, "y": lh_y,      "z": 2.0, "confidence": 1.0},
            "RIGHT_HAND":     {"x":  0.30 + sway, "y": rh_y,      "z": 2.0, "confidence": 1.0},
            "TORSO":          {"x":  0.00,        "y": 1.10,      "z": 2.0, "confidence": 1.0},
            "LEFT_HIP":       {"x": -0.12,        "y": 0.90,      "z": 2.0, "confidence": 1.0},
            "RIGHT_HIP":      {"x":  0.12,        "y": 0.90,      "z": 2.0, "confidence": 1.0},
            "LEFT_KNEE":      {"x": -0.12,        "y": 0.50,      "z": 2.0, "confidence": 1.0},
            "RIGHT_KNEE":     {"x":  0.12,        "y": 0.50,      "z": 2.0, "confidence": 1.0},
            "LEFT_FOOT":      {"x": -0.12,        "y": 0.05,      "z": 2.0, "confidence": 1.0},
            "RIGHT_FOOT":     {"x":  0.12,        "y": 0.05,      "z": 2.0, "confidence": 1.0},
        }


# ═════════════════════════════════════════════════════
#  Gesture detector
# ═════════════════════════════════════════════════════
class GestureDetector:
    def __init__(self):
        self._last_trigger = {}
        self._smooth       = {}
        self._lc           = 0   # low-confidence frame counter
        self._dbg          = 0   # debug log counter

    def _debounce(self, name):
        now = time.time()
        if now - self._last_trigger.get(name, 0) > DEBOUNCE_SECS:
            self._last_trigger[name] = now
            return True
        return False

    def _smooth_val(self, key, value):
        prev     = self._smooth.get(key, value)
        smoothed = prev + SMOOTHING * (value - prev)
        self._smooth[key] = smoothed
        return smoothed

    def detect(self, joints):
        if not joints:
            return None

        lh   = joints.get("LEFT_HAND",      {"y": 0, "confidence": 0})
        rh   = joints.get("RIGHT_HAND",     {"y": 0, "confidence": 0})
        ls   = joints.get("LEFT_SHOULDER",  {"y": 0, "confidence": 0})
        rs   = joints.get("RIGHT_SHOULDER", {"y": 0, "confidence": 0})
        head = joints.get("HEAD",           {"y": 0, "confidence": 0})

        # Confidence gate — lowered to 0.25 to match MediaPipe's 0.3 threshold
        confident = (lh["confidence"] > 0.25 and rh["confidence"] > 0.25 and
                     ls["confidence"] > 0.25 and rs["confidence"] > 0.25)
        if not confident:
            self._lc += 1
            if self._lc % 60 == 1:
                print(f"[Gesture] Low conf: LH={lh['confidence']:.2f} "
                      f"RH={rh['confidence']:.2f} LS={ls['confidence']:.2f} "
                      f"RS={rs['confidence']:.2f}")
            return {"tracked": False}

        shoulder_avg_y = (ls["y"] + rs["y"]) / 2.0
        lh_raised = lh["y"] > shoulder_avg_y + RAISE_THRESHOLD
        rh_raised = rh["y"] > shoulder_avg_y + RAISE_THRESHOLD
        both      = lh_raised and rh_raised

        mode_change = False
        if rh_raised and not both:
            mode_change = self._debounce("right_raised")

        speed_ratio = 0.0
        if lh_raised and not both:
            low  = shoulder_avg_y + RAISE_THRESHOLD
            high = head["y"] + 0.30
            speed_ratio = max(0.0, min(1.0, (lh["y"] - low) / max(high - low, 0.01)))

        zoom_ratio = 0.5
        if both:
            low   = shoulder_avg_y + RAISE_THRESHOLD
            high  = head["y"] + 0.30
            avg_y = (lh["y"] + rh["y"]) / 2.0
            zoom_ratio = max(0.0, min(1.0, (avg_y - low) / max(high - low, 0.01)))

        speed_ratio = self._smooth_val("speed", speed_ratio)
        zoom_ratio  = self._smooth_val("zoom",  zoom_ratio)

        self._dbg += 1
        if self._dbg % 60 == 1:
            print(f"[Gesture] tracked | LH={lh['y']:+.3f} RH={rh['y']:+.3f} "
                  f"sh={shoulder_avg_y:+.3f} | lh↑={lh_raised} rh↑={rh_raised} "
                  f"both={both} | clients={len(clients)}")

        return {
            "tracked":      True,
            "right_raised": rh_raised and not both,
            "left_raised":  lh_raised and not both,
            "both_raised":  both,
            "mode_change":  mode_change,
            "speed_ratio":  round(speed_ratio, 4),
            "zoom_ratio":   round(zoom_ratio,  4),
            "joints": {
                k: {
                    "x": round(v["x"], 4),
                    "y": round(v["y"], 4),
                    "c": round(v.get("confidence", 1.0), 3),
                }
                for k, v in joints.items()
            },
        }


# ═════════════════════════════════════════════════════
#  WebSocket server
# ═════════════════════════════════════════════════════
clients  = set()
_provider = None   # set by main() so handler can forward config messages


async def broadcast(msg):
    if clients:
        data = json.dumps(msg)
        await asyncio.gather(*[c.send(data) for c in clients], return_exceptions=True)


async def handler(ws):
    clients.add(ws)
    addr = getattr(ws, "remote_address", "?")
    print(f"[WS] Client connected ({addr}) — total: {len(clients)}")
    # Send current preprocessing config so debug sliders initialise correctly
    if _provider and hasattr(_provider, 'get_config'):
        try:
            await ws.send(json.dumps({
                "type": "server_config",
                "params": _provider.get_config()
            }))
        except Exception:
            pass
    try:
        async for raw in ws:
            try:
                data = json.loads(raw)
                if data.get('type') == 'config' and _provider:
                    _provider.apply_config(data.get('params', {}))
                elif data.get('type') == 'save_config' and _provider:
                    ok = _provider.save_config()
                    try:
                        await ws.send(json.dumps({
                            'type': 'config_saved',
                            'ok':   ok,
                            'file': 'kinect_config.json',
                        }))
                    except Exception:
                        pass
            except Exception as ex:
                print(f"[Config] parse error: {ex}")
    except Exception:
        pass
    finally:
        clients.discard(ws)
        print(f"[WS] Client disconnected — total: {len(clients)}")


async def kinect_loop(provider, detector, fps=20):
    interval  = 1.0 / fps
    loop      = asyncio.get_running_loop()
    is_debug  = getattr(provider, '_debug', False)
    print(f"[Loop] Streaming at {fps} fps …")
    if is_debug:
        print(f"[Debug] ★ Debug mode ON — camera frames will be streamed to debug.html")
    else:
        print(f"[Debug] ⚠ Debug mode OFF — start with --debug to see camera feed")
    first_frame_sent = False
    while True:
        t0 = time.monotonic()
        # Run blocking freenect read + MediaPipe inference in a thread pool
        # so the asyncio event loop (and WebSocket sends) stay responsive.
        joints  = await loop.run_in_executor(None, provider.get_frame)
        gesture = detector.detect(joints)
        if gesture:
            msg = dict(gesture)
        elif is_debug:
            # No pose detected — send a stub so the camera frame still arrives
            msg = {"tracked": False}
        else:
            msg = None

        if msg is not None:
            if is_debug:
                # Attach camera frame (base64 JPEG 320×240) and 2-D landmarks
                frame_b64 = getattr(provider, '_dbg_frame', None)
                if frame_b64:
                    msg['frame_b64'] = frame_b64
                    if not first_frame_sent:
                        kb = len(frame_b64) * 3 / 4 / 1024
                        print(f"[Debug] First frame sent! ({kb:.1f} KB JPEG)")
                        first_frame_sent = True
                else:
                    if not first_frame_sent:
                        print(f"[Debug] WARNING: _dbg_frame is None — frame not captured yet")
                if getattr(provider, '_dbg_j2d', None):
                    msg['joints_2d'] = provider._dbg_j2d
            await broadcast(msg)
        elapsed = time.monotonic() - t0
        await asyncio.sleep(max(0, interval - elapsed))


async def main(args):
    global _provider
    if args.simulate:
        provider = SimulatedProvider()
    else:
        if args.color:
            mode = "color"
        elif args.depth:
            mode = "depth"
        else:
            mode = "ir"
        provider = KinectProvider(
            mode=mode,
            lite=not args.full,
            tilt_degrees=args.tilt,
            mirror=args.mirror,
        )
        provider._debug = args.debug
    _provider = provider

    detector = GestureDetector()

    host, port = "localhost", args.port
    print(f"[WS] Listening on ws://{host}:{port}")
    print(f"[WS] Open mandala.html — it will connect automatically.")
    print(f"     Ctrl+C to quit.\n")

    serve_fn = (getattr(_ws_asyncio, "serve", None) if _ws_asyncio else None) or websockets.serve
    async with serve_fn(handler, host, port):
        await kinect_loop(provider, detector, fps=args.fps)


# ─────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Kinect → WebSocket bridge for Mandala Kaleidoscope")
    parser.add_argument("--simulate", action="store_true",
                        help="Animated fake skeleton, no Kinect needed")
    parser.add_argument("--ir",     action="store_true",
                        help="(default) IR camera — works in any light")
    parser.add_argument("--color",  action="store_true",
                        help="RGB color camera (needs ambient light)")
    parser.add_argument("--depth",  action="store_true",
                        help="Depth camera (works in darkness)")
    parser.add_argument("--full",   action="store_true",
                        help="Use full accuracy model (slower, default is lite)")
    parser.add_argument("--mirror", action="store_true",
                        help="Flip image horizontally (try if L/R gestures swapped)")
    parser.add_argument("--debug",  action="store_true",
                        help="Stream camera frames + 2-D joints to debug.html")
    parser.add_argument("--tilt",   type=int, default=0, metavar="DEG",
                        help="Motor tilt degrees: +20=up, -10=down (range -27..27)")
    parser.add_argument("--port",   type=int, default=8765,
                        help="WebSocket port (default: 8765)")
    parser.add_argument("--fps",    type=int, default=20,
                        help="Target frames per second (default: 20)")
    args = parser.parse_args()

    try:
        asyncio.run(main(args))
    except KeyboardInterrupt:
        print("\n[Exit] Shutting down.")
