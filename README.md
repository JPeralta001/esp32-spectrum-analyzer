# ESP32 Spectrum Analyzer - Minimal Version (~400 lines total)

## Files (Only 3 code files!)

```
esp32_spectrum_analyzer/
├── platformio.ini          # PlatformIO config
├── src/main.cpp            # ESP32 Firmware (~180 lines)
└── python_gui/
    ├── simple_gui.py       # Python GUI (~250 lines)
    └── requirements.txt    # Python deps
```

## Quick Start (VS Code + PlatformIO)

### 1. Flash ESP32 Firmware
```bash
# Open folder in VS Code with PlatformIO extension
# Click PlatformIO → Upload (or Ctrl+Alt+U)
# Monitor: PlatformIO → Serial Monitor (115200 baud)
```

### 2. Run Python GUI
```bash
cd python_gui
pip install -r requirements.txt
python simple_gui.py
```

### 3. Use It
1. Select ESP32 port in dropdown → **Connect**
2. Click **▶ Start** to stream
3. Play/sing a note → Piano key lights up with tuning!

## Hardware (I2S Microphone)
| Mic Pin | ESP32 GPIO |
|---------|------------|
| VDD     | 3.3V       |
| GND     | GND        |
| SD      | GPIO 22    |
| WS      | GPIO 25    |
| SCK     | GPIO 26    |
| L/R     | GND        |

Tested with: **INMP441**, **ICS43434** MEMS mics

## Features
- **Real-time spectrum** (30-60 FPS) via binary serial protocol
- **Note detection** → shows note name (A4, C#5), frequency, cents deviation
- **Piano keyboard** (48 keys C2-C6) with color-coded tuning:
  - 🟢 Green = In tune (±10¢)
  - 🟡 Yellow = Close (±20¢)
  - 🟠 Orange = Off (±35¢)
  - 🔴 Red = Way off (>35¢)
- **Gain control** (-20 to +20 dB)
- **Noise calibration** button

## Architecture
```
ESP32 (C++)                          Python GUI (PyQt6)
┌──────────────────┐    USB Serial    ┌────────────────────┐
│ I2S → DMA → FFT  │ ───────────────► │ Spectrum Plot      │
│ Hanning window   │  Binary packets  │ Waterfall (opt)    │
│ Peak detection   │                  │ Piano Widget       │
│ 1024-pt @ 16kHz  │                  │ Note Detection     │
└──────────────────┘                  └────────────────────┘
     Core 0: Audio                    Main Thread: GUI
     Core 1: FFT (FreeRTOS)
```

## Troubleshooting
| Issue | Fix |
|-------|-----|
| No port found | Install CP210x/CH340 driver; try different USB cable |
| "Port busy" | Close PlatformIO Serial Monitor first |
| Flat spectrum | Check wiring (WS=25, SCK=26, SD=22, L/R=GND); increase Gain |
| Wrong note | Click 🎯 Calibrate in silence; lower Peak Threshold |

## Requirements
- **ESP32**: ArduinoFFT library (auto-installed via PlatformIO)
- **Python**: `pip install pyqt6 pyqtgraph pyserial numpy`

---

**Total: ~430 lines** (180 C++ + 250 Python) - matches your classmates' base project size!