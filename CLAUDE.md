# CLAUDE.md - ESP32 Spectrum Analyzer Project Context

> **Propósito**: Documento de contexto para que cualquier IA (Claude, Cursor, Copilot, etc.) entienda el proyecto completo al abrirlo en otra computadora.

---

## 📋 Resumen del Proyecto

**ESP32 Spectrum Analyzer** - Analizador de espectro en tiempo real con detección de notas musicales.

### Arquitectura Híbrida (C++ + Python)
- **ESP32 (C++)**: Captura audio I2S → FFT 1024 pts → Protocolo binario serie
- **Python GUI (PyQt6)**: Espectro tiempo real + Piano 48 teclas + Detección de nota con cents

### Objetivo Educativo
Práctica 2 - Sistemas y Señales: DSP embebido, FreeRTOS, visualización tiempo real, detección de pitch musical.

---

## 🗂️ Estructura Actual (6 archivos mínimos)

```
esp32_spectrum_analyzer/
├── .gitignore
├── CLAUDE.md                 ← ESTE ARCHIVO
├── platformio.ini            # Config PlatformIO (VS Code)
├── README.md                 # Documentación completa
├── src/
│   └── main.cpp              # Firmware ESP32 (171 líneas)
└── python_gui/
    ├── simple_gui.py         # GUI Python (365 líneas)
    └── requirements.txt      # pyqt6, pyqtgraph, pyserial, numpy
```

**Total: ~540 líneas de código** (versión minimalista solicitada)

---

## 🔧 Decisiones Técnicas Clave

### Firmware ESP32 (`src/main.cpp`)
| Aspecto | Decisión | Razón |
|---------|----------|-------|
| FFT | ArduinoFFT (no CMSIS-DSP) | Simplicidad, 0 dependencias extra |
| Ventana | Hanning hardcodeada | Buen compromiso general |
| Protocolo | Binario (MAGIC+CMD+LEN+DATA+CS) | Baja latencia, ~30-60 FPS |
| I2S | DMA 4 buffers × 256 samples | Estándar ESP32 Arduino |
| Picos | Top 8 > -40dB, distancia 3 bins | Suficiente para nota fundamental |
| Sample rate | 16 kHz fijo | Nyquist 8kHz cubre rango piano |
| FFT size | 1024 fijo | Resolución 15.6 Hz/bin |

### Python GUI (`python_gui/simple_gui.py`)
| Componente | Librería | Detalle |
|------------|----------|---------|
| Ventana/Widgets | PyQt6 | Nativo, tema Fusion dark |
| Gráficos | pyqtgraph | OpenGL acelerado, 60+ FPS |
| Serial | pyserial + threading | Worker thread no bloqueante |
| Piano | QPainter custom | 48 teclas C2-C6 (MIDI 36-83) |
| Nota detection | NumPy | freq→MIDI→cents deviation |

### Protocolo Serie (Binario)
```
ESP32 → PC:  0xAA | CMD | LEN(LE) | DATA... | CHECKSUM
  0x10  Spectrum:  sr(u16) | fft(u16) | bins(u16) | mag[f32×bins]
  0x11  Peaks:     count(u8) | (freq[f32], mag[f32])×count
  0x12  Status:    JSON string
  0x13  Error:     UTF-8 string
  0x1F  Pong:      (empty)

PC → ESP32:  0xAA | CMD | LEN | DATA | CS
  0x01  Start stream
  0x02  Stop stream
  0x03  Set config (JSON: gain_db, window, etc)
  0x04  Get config
  0x05  Calibrate noise floor
  0x0F  Ping
```

---

## 💻 Hardware Requerido

| Componente | Pines ESP32 | Notas |
|------------|-------------|-------|
| **I2S Mic (INMP441/ICS43434)** | | **OBLIGATORIO** |
| VDD | 3.3V | |
| GND | GND | |
| SD (Data) | GPIO 22 | |
| WS (LRCLK) | GPIO 25 | |
| SCK (BCLK) | GPIO 26 | |
| L/R | GND | Canal izquierdo (mono) |

**Probado con**: INMP441, ICS43434 (módulos breakout comunes)

---

## 🚀 Cómo Ejecutar

### En VS Code + PlatformIO (Recomendado)
```bash
# 1. Abrir carpeta en VS Code
# 2. PlatformIO → Upload (Ctrl+Alt+U)
# 3. PlatformIO → Serial Monitor (115200) → CERRAR antes de GUI
```

### Python GUI
```bash
cd python_gui
pip install -r requirements.txt
python simple_gui.py
```

### Flujo de uso
1. GUI: Seleccionar puerto COM → **Connect**
2. GUI: **▶ Start** para iniciar streaming
3. Tocar/cantar → Piano se ilumina con nota detectada
4. **🎯 Calibrate** en silencio para noise floor

---

## 🎹 Visualización Piano - Código de Colores

| Color | Cents | Significado |
|-------|-------|-------------|
| 🟢 **Verde** (#00FF00) | ±10¢ | **Afinado** |
| 🟡 **Amarillo** (#FFFF00) | ±20¢ | Cercano |
| 🟠 **Naranja** (#FFA500) | ±35¢ | Desafinado |
| 🔴 **Rojo** (#FF0000) | >35¢ | Muy desafinado |
| 🔵 **Azul** | Adyacentes | Teclas vecinas a la detectada |

**Rango**: 48 teclas = C2 (MIDI 36) a C6 (MIDI 83) — cubre 4 octavas centrales del piano.

---

## 📝 Historial de Conversación / Contexto

### Solicitud Original
> "Generame el proyecto/practica, que se mecniona en el pdf en la carpeta"

### Evolución del Proyecto
1. **Versión 1** (over-engineered): 25+ archivos, FreeRTOS multi-core, CMSIS-DSP, TFT, Web dashboard, CMake, ESP-IDF, etc.
2. **Feedback usuario**: "demasiados archivos, mis compañeros lo hicieron en 400 líneas, quiero minimalista"
3. **Versión 2** (actual): 6 archivos, ~540 líneas, ArduinoFFT + PyQt6, protocolo binario simple

### Decisiones del Usuario
- ✅ VS Code + PlatformIO (no ESP-IDF ni Arduino IDE)
- ✅ Python GUI separado (no Serial Plotter ni TFT)
- ✅ Detección de notas musicales + piano visual
- ✅ Minimalista: ~400-500 líneas total
- ✅ GitHub repo para sincronizar casa/escuela

### Comandos Git Ejecutados
```bash
git init
git add . && git commit -m "ESP32 Spectrum Analyzer - minimal version"
gh auth login  # (usuario autenticado manualmente)
gh repo create esp32-spectrum-analyzer --public --source=. --remote=origin --push
git branch -M main && git push -u origin main
```

**Repo**: https://github.com/JPeralta001/esp32-spectrum-analyzer

---

## ⚠️ Problemas Conocidos / Limitaciones

| Issue | Workaround |
|-------|------------|
| Sample rate fijo 16kHz | Cambiar `SAMPLE_RATE` en main.cpp y recompilar |
| Ventana Hanning hardcodeada | Modificar loop de ventana en main.cpp |
| Solo nota fundamental (monofónico) | Para acordes se requiere peak tracking avanzado |
| Ruido ambiental afecta detección | Usar **🎯 Calibrate** en silencio antes de tocar |
| Latencia ~64ms (1024 samples @ 16kHz) | Reducir FFT_SIZE a 512 si se necesita menos latencia |
| Puerto COM "busy" | Cerrar Serial Monitor de PlatformIO antes de GUI |

---

## 🔄 Próximos Pasos Sugeridos (si se retoma)

1. **Configuración dinámica** por JSON (sample_rate, fft_size, window_type)
2. **Waterfall/Spectrograma** en GUI (ya tiene base en `simple_gui.py`)
3. **Exportar CSV/WAV** desde GUI
4. **MIDI output** virtual para DAW
5. **Detección polifónica** (múltiples picos simultáneos)
6. **Afinación personalizable** (A4 = 432Hz, 442Hz, etc.)

---

## 📌 Para la Próxima Sesión (en otra PC)

Al abrir el proyecto en otra computadora:

```bash
# 1. Clonar
git clone https://github.com/JPeralta001/esp32-spectrum-analyzer.git
cd esp32-spectrum-analyzer

# 2. VS Code + PlatformIO → Upload

# 3. Python GUI
cd python_gui
pip install -r requirements.txt
python simple_gui.py
```

**Contexto clave para la IA**:
- Usuario prefiere **español** y **código minimalista**
- Trabajo entre **casa (desktop) y escuela (laptop)** via git
- **No agregar complejidad innecesaria** (evitar over-engineering)
- Hardware: **ESP32 DevKit + INMP441/ICS43434**
- Target: **Práctica universitaria Sistemas y Señales**

---

## 📊 Estado Actual del Código (Checksums mentales)

`src/main.cpp` (171 líneas):
- `i2s_init()`: I2S master RX, 16-bit, left channel, DMA
- `loop()`: Acumula 1024 samples → Hanning → ArduinoFFT → mag dB → send binary
- Serial parser: state machine para protocolo binario
- Comandos: start/stop/ping/config/calibrate

`python_gui/simple_gui.py` (365 líneas):
- `SerialWorker`: QThread + pyserial, emite signals spectrum/peaks
- `PianoWidget`: QPainter, 48 teclas, highlight por nota detectada
- `MainWindow`: PyQtGraph BarGraphItem (espectro) + ScatterPlotItem (picos)
- Note detection: freq→MIDI float→cents→nombre nota (C, C#, D...)

---

*Generado automáticamente para preservar contexto entre sesiones y máquinas.*
*Última actualización: $(date)*