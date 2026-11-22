# CLAUDE.md - ESP32 Spectrum Analyzer Project Context

> **Propósito**: Documento de contexto para que cualquier IA (Claude, Cursor, Copilot, etc.) entienda el proyecto completo al abrirlo en otra computadora.

---

## 📋 Resumen del Proyecto

**ESP32 Spectrum Analyzer** - Analizador de espectro en tiempo real con detección de notas musicales.

### Arquitectura Híbrida (C++ + Python)
- **ESP32 (C++)**: Captura audio **ADC** (micrófono electret) → FFT 1024 pts → Protocolo binario serie
- **Python GUI (PyQt6)**: Espectro tiempo real + Piano 48 teclas + Detección de nota con cents

### Objetivo Educativo
Práctica 2 - Sistemas y Señales: DSP embebido, ADC continuo, visualización tiempo real, detección de pitch musical.

---

## 🗂️ Estructura Actual (6 archivos mínimos)

```
esp32_spectrum_analyzer/
├── .gitignore
├── CLAUDE.md                 ← ESTE ARCHIVO
├── platformio.ini            # Config PlatformIO (VS Code)
├── README.md                 # Documentación completa
├── src/
│   └── main.cpp              # Firmware ESP32 (ADC + ArduinoFFT)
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
| **Audio** | **ADC Continuous (ESP-IDF driver)** | **Micrófono electret analógico** |
| ADC Channel | ADC1_CH0 (GPIO 36/VP) | Solo ADC1 usable con WiFi |
| Sample rate | 16 kHz fijo | Nyquist 8kHz cubre rango piano |
| FFT size | 1024 fijo | Resolución 15.6 Hz/bin |
| Picos | Top 8 > -40dB, distancia 3 bins | Suficiente para nota fundamental |

### Python GUI (`python_gui/simple_gui.py`)
| Componente | Librería | Detalle |
|------------|----------|---------|
| Ventana/Widgets | PyQt6 | Nativo, tema Fusion dark |
| Gráficos | pyqtgraph | OpenGL acelerado, 60+ FPS |
| Serial | pyserial + threading | Worker thread no bloqueante |
| Piano | QPainter custom | 48 teclas C2-C6 (MIDI 36-83) |
| Nota detection | NumPy | freq→MIDI→cents deviation |

### Protocolo Serie (Binario) - **Sin cambios**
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

## 💻 Hardware Requerido - **MICRÓFONO ELECTRET (Steren)**

### Conexión Mínima (GPIO 36 / ADC1_CH0 / VP)
```
Electret (2 patitas)                    ESP32 DevKit
┌─────────────────┐                     ┌─────────────────┐
│  + (Vout)  ─────┼── 2.2kΩ ── 3.3V     │                 │
│                 │          │          │                 │
│                 ├── 10µF ──┼──────────┤ GPIO 36 (VP)    │  ← ADC1_CH0
│                 │    (+)     │         │                 │
│  - (GND)  ──────┼────────────┼─────────┤ GND             │
└─────────────────┘            │         └─────────────────┘
                               │
                              GND
```

### Componentes Necesarios
| Componente | Valor | Función |
|------------|-------|---------|
| **Micrófono electret** | Steren 250-015 o similar | Cápsula 2 patitas |
| **Resistor carga** | 2.2 kΩ | Bias/polarización (a 3.3V) |
| **Capacitor acople** | 10 µF (electrolítico) | Bloquea DC, pasa audio |
| **Preamplificador** | **RECOMENDADO** | Ver abajo |

> **⚠️ IMPORTANTE**: El ADC del ESP32 es **ruidoso (SNR ~50dB)**, **no lineal** y tiene **impedancia de entrada alta**. Para resultados decentes **necesitas un preamplificador**.

### Preamplificadores Recomendados (fáciles de conseguir)
| Módulo | Ganancia | Alimentación | Notas |
|--------|----------|--------------|-------|
| **MAX4466** | 25x-125x (ajustable) | 2.4-5.5V | Bajo ruido, rail-to-rail |
| **MAX9814** | 60x fijo (AGC) | 2.7-5.5V | Control automático de ganancia |
| **LM358** (DIY) | 10x-100x | 3.3-5V | Barato, requiere componentes |
| **Electret breakout Steren** | ~10x | 3.3-5V | Si venden módulo completo |

**Sin preamp**: Señal muy débil, mucho ruido, detección poco fiable.
**Con preamp (MAX4466/MAX9814)**: Funciona bien para práctica educativa.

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
4. **🎯 Calibrate** en silencio para noise floor (ajusta offset DC)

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
1. **Versión 1** (over-engineered): 25+ archivos, FreeRTOS multi-core, CMSIS-DSP, I2S MEMS, TFT, Web dashboard, CMake, ESP-IDF, etc.
2. **Feedback usuario**: "demasiados archivos, mis compañeros lo hicieron en 400 líneas, quiero minimalista"
3. **Versión 2**: 6 archivos, ~540 líneas, ArduinoFFT + PyQt6, **I2S MEMS (INMP441)**
4. **Versión 3 (actual)**: Cambio a **micrófono electret analógico (Steren)** → ADC Continuous driver

### Decisiones del Usuario
- ✅ VS Code + PlatformIO (no ESP-IDF ni Arduino IDE)
- ✅ Python GUI separado (no Serial Plotter ni TFT)
- ✅ Detección de notas musicales + piano visual
- ✅ Minimalista: ~400-500 líneas total
- ✅ GitHub repo para sincronizar casa/escuela
- ✅ **Hardware: Micrófono electret Steren + preamp → GPIO 36**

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

## ⚠️ Limitaciones ESPECÍFICAS del Electret + ADC ESP32

| Limitación | Impacto | Mitigación |
|------------|---------|------------|
| **ADC 12-bit (no 16/24-bit)** | Rango dinámico ~72dB teórico, real ~50-55dB | Usar preamp, ganancia adecuada |
| **No linealidad ADC** | Armónicos espurios, distorsión | Calibración, ventana Hanning ayuda |
| **Ruido 1/f + térmico** | Piso de ruido alto en bajas frecuencias | 🎯 Calibrate, high-pass digital |
| **Solo ADC1 usable con WiFi** | GPIO 36,39,34,35,32,33 | Usar GPIO 36 (VP) o 39 (VN) |
| **Offset DC variable** | Componente DC grande en FFT | Capacitor 10µF + calibración SW |
| **Impedancia entrada alta** | Capta ruido EMI/RFI | Cable blindado, preamp cerca del mic |
| **Sample rate max ~100kHz cont.** | 16kHz OK, >50kHz inestable | Mantener 16kHz |
| **Jitter de reloj APLL** | Precisión de frecuencia ±0.5% | Aceptable para práctica educativa |

### Comparativa: I2S MEMS vs Electret+ADC
| Métrica | INMP441 (I2S) | Electret + ADC ESP32 |
|---------|---------------|---------------------|
| SNR | 61 dB | 45-55 dB (con preamp) |
| THD | <0.5% | 1-3% |
| Linealidad | Excelente | Regular |
| Facilidad wiring | 4-5 cables | 2-3 cables + componentes |
| Costo micrófono | $3-5 | $1-2 (capsula sola) |
| Componentes extra | Ninguno | Resistor, cap, **preamp** |
| Detección notas | Fiable | Funciona con preamp bueno |

---

## 🔄 Próximos Pasos Sugeridos (si se retoma)

1. **Configuración dinámica** por JSON (sample_rate, fft_size, window_type)
2. **Waterfall/Spectrograma** en GUI (ya tiene base en `simple_gui.py`)
3. **Exportar CSV/WAV** desde GUI
4. **MIDI output** virtual para DAW
5. **Detección polifónica** (múltiples picos simultáneos)
6. **Afinación personalizable** (A4 = 432Hz, 442Hz, etc.)
7. **Filtro digital high-pass** (eliminar rumble <80Hz)
8. **Promediado de FFTs** (reducir varianza ruido)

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
- Hardware: **ESP32 DevKit + Micrófono Electret Steren + Preamp (MAX4466/MAX9814) → GPIO 36**
- Target: **Práctica universitaria Sistemas y Señales**
- **ADC Continuous driver (ESP-IDF) desde Arduino framework**

---

## 📊 Estado Actual del Código

`src/main.cpp` (~180 líneas):
- `adc_init()`: ADC Continuous driver (ESP-IDF), 16kHz, 12-bit, GPIO 36
- `loop()`: `adc_continuous_read()` → acumula 1024 samples → Hanning → ArduinoFFT → mag dB → send binary
- Serial parser: state machine para protocolo binario
- Comandos: start/stop/ping/config/calibrate
- Conversión ADC: (raw - 2048) * 16 → int16_t centrado en 0

`python_gui/simple_gui.py` (365 líneas): **Sin cambios**
- `SerialWorker`: QThread + pyserial, emite signals spectrum/peaks
- `PianoWidget`: QPainter, 48 teclas, highlight por nota detectada
- `MainWindow`: PyQtGraph BarGraphItem (espectro) + ScatterPlotItem (picos)
- Note detection: freq→MIDI float→cents→nombre nota (C, C#, D...)

---

*Generado automáticamente para preservar contexto entre sesiones y máquinas.*
*Última actualización: Cambio a micrófono electret analógico (Steren) + ADC Continuous*