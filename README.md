# SyncTone

[English](README.md) | [日本語](README.ja.md) | [한국어](README.ko.md) | [繁體中文](README.zh-TW.md) | [简体中文](README.zh-CN.md)

![SyncTone - Auto Audio & Video Sync for OBS](assets/banner_en.png)

---

**"Transparent, visible, and millisecond-accurate."**  
An open-source OBS audio synchronization assistant designed for singing and music streamers.

---

## Features

* **Sub-Millisecond Accuracy Detection**  
  Measures latency with sub-0.1 ms precision using logarithmic chirp signals (500 Hz – 4000 Hz) optimized for human hearing and noise rejection, combined with FFT cross-correlation and parabolic peak interpolation.
* **Lightweight & Low Resource Consumption (Electron-Free)**  
  Built natively with Python + PySide6 (Qt 6) + pyqtgraph for near-instant startup and minimal memory footprint.
* **Visual Feedback for Peace of Mind**  
  No black-box mystery. Visually inspect reference and microphone signal alignment along with the cross-correlation peak directly on clear interactive graphs. Also supports multi-run measurement (1 / 3 / 5 runs using the median), live **"🎤 Input Level"** & **"Test Sound"** checks, and **"Invert Polarity (Phase Invert)"** for inverted microphones.
* **Full OBS Studio 28+ (WebSocket v5) Integration**  
  Instantly applies detected delay (ms) to target OBS audio sources (Desktop Audio or Microphone) with a single click.
* **Linked Video Render Delay for Karaoke, Rhythm Games & Webcams**  
  Synchronizes video sources (Game Capture, Capture Cards, Webcams) via OBS "Render Delay" filters alongside audio, eliminating early karaoke lyrics (flying text) and camera desync.
* **AV Sync Checker (Visual & Auto-Record Calibration)**  
  Verify and calibrate video-audio sync on the spot. Alongside real-time **"📺 Visual & Beep (AV Sync)"**, SyncTone includes **"⏺ Auto-Record & Measure"**, which creates a temporary measurement scene, runs up to 3 closed-loop verification passes, restores your original OBS setting, and proposes a recommended Render Delay value to apply with one click. Manual file analysis (**"📂 Analyze file..."**) and a dedicated Direct3D 11 target window for OBS **Game Capture** are also included.
* **100% Local & Privacy-Conscious**  
  Zero telemetry or internet traffic. Audio recordings are analyzed strictly in memory and immediately discarded.

---

## System Architecture

* **GUI**: PySide6 (Qt 6)
* **Waveform Visualization**: pyqtgraph (low-overhead, high-framerate plotting)
* **Audio I/O**: sounddevice (PortAudio / Windows WASAPI)
* **DSP / Analysis**: NumPy / SciPy (cross-correlation analysis & chirp generation)
* **Recording Decode / AV Sync Analysis**: PyAV (FFmpeg-based video & audio decoding)
* **OBS Integration**: obsws-python (WebSocket v5 protocol)

---

## Quick Start

### 1. Environment Setup & Installation

```bash
# Create virtual environment
python -m venv .venv

# Activate (PowerShell)
.venv\Scripts\Activate.ps1

# Install package and dependencies
pip install -e .
```

### 2. Launching the App

```bash
python run.py
```
or
```bash
synctone
```

---

## How to Use

1. **Verify OBS Studio Settings**  
   * In OBS Studio, open `[Tools]` → `[WebSocket Server Settings]` and ensure the WebSocket server is enabled (default port: 4455).
2. **Launch & Connect SyncTone**  
   * Open SyncTone, enter your port and server password (if configured), and click **"Connect to OBS"**.
3. **Select Audio Devices & Check Input**  
   * Select your playback device (earphones/speakers used for backing tracks) and recording device (the microphone you want to calibrate).
   * Optionally use **"Test Sound"** and **"🎤 Input Level"** to verify microphone pickup before measuring.
4. **Run Latency Measurement**  
   * Choose the run count (default: `3 runs`, median used), **take off your earphone, and place it directly against your microphone**.
   * Click **"Start Measurement"** (a quiet ~1.5-second sweep tone plays per run).
5. **Inspect Waveforms & Fine-Tune**  
   * Check the detected delay (ms), waveform alignment, and correlation peak.
   * Click **"⚡ Apply Measured"** to load the measured offset into the preview and trim controls (adjust further with **"Invert Polarity (Phase Invert)"** or the slider if needed).
6. **Apply to OBS**  
   * Choose your target audio source (e.g., `Desktop Audio (Recommended: delay backing track)`).
   * **If syncing karaoke lyrics screens or live camera feeds:**
     * Check **"🎥 Link Render Delay to Video Source (Karaoke/Live Cam)"** and select your video source (Game Capture, Capture Card, etc.).
   * Click **"📤 Apply Result to OBS"** (audio sync offset and video render delay are applied immediately).
7. **Verify & Auto-Calibrate Video Delay with AV Sync Checker**  
   * Click **"🎧 AV Sync Checker"** to open the verification window (if using OBS Game Capture, click **"🎮 Open Game Capture Window"** to open the dedicated Direct3D 11 target window).
   * **📺 Visual & Beep Mode**: Capture the window in OBS and visually verify that the center flash and beep sound align when the sweep bar crosses `0 ms`.
   * **⏺ Auto-Record & Measure (Recommended)**: Creates a temporary OBS scene (`SyncTone 測定用`), records and analyzes up to 3 closed-loop passes to converge, restores your starting OBS value, and proposes the recommended Render Delay for you to apply with one click (your calibrated audio sync offset is preserved).
   * **📐 Recording Analysis (Timecode) Mode**: You can also manually record ~5 seconds in OBS and load it via **"📂 Analyze file..."**.
   * Fine-tune latency on the fly using the `±1 ms` and `±5 ms` buttons at the bottom of the verification window.

---

## Running Tests

```bash
pytest tests/ -v
```

---

## Building Standalone Executable (.exe)

You can build a portable, single-file executable (`dist/SyncTone.exe`) that runs on Windows without requiring a Python environment:

```bash
pip install -e .[dev]
python build.py
```

---

## License

MIT License
