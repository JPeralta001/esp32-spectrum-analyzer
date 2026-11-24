# Práctica 2: analizador de espectro en tiempo real con ESP32

Señales y Sistemas · 2.ª parte: análisis en el dominio de la frecuencia · Entrega: 02/dic/2026

El ESP32 muestrea a 16 kHz con su ADC (DMA), calcula una FFT de 2048 puntos con ventana de Hann, la expresa en dBFS, la cuantifica a 8 bits y la envía a la PC con el protocolo de la Tabla 3. En la PC, un receptor en Python la grafica en tiempo real. Como extras: detección de notas con un piano (Extra B), etapa analógica con micrófono electret (Extra A) y herramientas de diagnóstico.

## Documentación

| Documento | Para qué |
|---|---|
| [docs/PASOS.md](docs/PASOS.md) | **Paso a paso:** cada requisito con su código, dónde está (archivo:línea) y qué hace cada parte |
| [docs/CUESTIONARIO.md](docs/CUESTIONARIO.md) | Respuestas desarrolladas de P1–P5 |
| [docs/VALIDACION.md](docs/VALIDACION.md) | Cómo hacer V1–V5 **con el ADC real** sin generador, qué debe salir y las «advertencias de interpretación» del PDF |
| [docs/AUDITORIA.md](docs/AUDITORIA.md) | Revisión honesta contra el PDF: qué cumple, qué se adaptó y por qué, qué es extra, qué falta |
| [docs/EXTRA_A_HARDWARE.md](docs/EXTRA_A_HARDWARE.md) | Circuito del micrófono, ruido medido, diagnóstico sin instrumentos |
| [docs/EXTRA_B_NOTAS.md](docs/EXTRA_B_NOTAS.md) | Algoritmo de detección de notas y resultados |
| [docs/NYQUIST.md](docs/NYQUIST.md) | **Demostración de Nyquist** con fs variable: qué señales usar y qué debe verse |
| [docs/reporte/](docs/reporte/LEEME.md) | **Plantilla del reporte para Overleaf** (IEEE, 2 columnas) y generador de figuras |

## Estructura: qué es de la actividad principal y qué es extra

```
esp32-spectrum-analyzer/
├── platformio.ini                     configuración de PlatformIO (versión fija de la plataforma)
│
├── src/                               ══ ACTIVIDAD 1: FIRMWARE ══
│   ├── main.cpp                       5.1 a) adquisición (ADC + DMA, tramas de 2048 con salto de 800)
│   │                                  5.1 c) transmisión (Tabla 3) · 3 tareas en sus núcleos + colas
│   ├── dsp.h                          5.1 b) Pasos 1-7: quitar DC, Hann, FFT, magnitud, dBFS, saturar, 8 bits
│   └── extras.h                       EXTRA: voltímetro/osciloscopio de diagnóstico (no requerido)
│
├── pc/                                ══ PROGRAMAS DE LA PC ══
│   ├── analizador.py                  GUI completa: Actividad 2 + todos los extras (la que usas normalmente)
│   ├── actividad2_receptor/           ══ ACTIVIDAD 2 ══
│   │   ├── receptor_basico.py         5.2 a-e SOLO lo que pide la actividad (corto, para la defensa)
│   │   └── protocolo.py               receptor que usa la GUI completa (Tabla 3 + paquetes extra)
│   ├── extra_b_notas/                 EXTRA B (+20): detector_notas.py
│   ├── extra_a_diagnostico/           EXTRA A (apoyo): diagnostico.py (voltímetro, osciloscopio)
│   ├── pruebas_sin_hardware/          EXTRA: audios de prueba, generador por la salida de audio,
│   │                                  audio inyectado por USB (sin ADC)
│   └── requirements.txt
│
├── tests/                             pruebas automáticas (sin hardware + grabaciones reales)
└── docs/                              documentación (ver tabla de arriba)
```

## Cómo usarlo

En esta PC usa **`py`** en lugar de `python` (el comando `python` abre la Microsoft Store). En VS Code todo está en `Ctrl+Shift+P` → **Tasks: Run Task**.

| Tarea | Comando |
|---|---|
| Compilar y subir el firmware | Tarea «2. Firmware: compilar y subir al ESP32» (o el botón → de PlatformIO) |
| Receptor mínimo de la Actividad 2 | `cd pc/actividad2_receptor` → `py receptor_basico.py COM6` |
| GUI completa | Tarea «3. Abrir la GUI» o `cd pc` → `py analizador.py` |
| Pruebas automáticas | Tarea «4. Pruebas sin hardware» o `py tests/test_pipeline.py` |

* **No abras el Serial Monitor** mientras usas la GUI: el puerto solo admite un programa a la vez.
* Si una subida falla con *«Wrong boot mode»*, reinténtala o mantén presionado **BOOT** al empezar a subir.
* El ESP32 transmite tramas de la Tabla 3 **desde que arranca**, sin necesidad de comandos.

### En la GUI
1. Elige el puerto y presiona **Conectar**.
2. Elige la **fuente**:
   * **🎤 ADC del ESP32:** mide lo que entra a GPIO34 (micrófono, o la salida de audio de la PC con la casilla 🔈 para V1–V4; ver [VALIDACION.md](docs/VALIDACION.md)).
   * **💻 Audio inyectado por USB (EXTRA):** la GUI manda muestras por el cable y **no pasan por el ADC**. Sirve para probar el procesamiento sin hardware.
3. Presiona **▶ Iniciar**. Las capturas (📷) y la prueba V5 se guardan en `pc/capturas/`.

## Detalles técnicos

* **Plataforma:** pioarduino **61.04.00** (Arduino-ESP32 4.0.0 / ESP-IDF 6.1.1), fijada en `platformio.ini`. `cache_dir = C:/pioc` evita que la instalación falle en Windows por rutas de más de 260 caracteres.
* **Muestreo en el ESP32 clásico:** el driver exige al menos 20 kHz, así que se muestrea a 32 kHz y se promedian pares (16 kHz efectivos). Ver [AUDITORIA.md](docs/AUDITORIA.md).
* **Protocolo** (ESP32 → PC): trama de la Tabla 3 `AA 55 | contador u16 | N_BINS u16 | q[1024]` (little-endian, 1030 B). Paquetes extra, **solo si la GUI los pide**: estadísticas `AA 56` (V5) y osciloscopio `AA 57`. De la PC al ESP32 van comandos `A5 5A | cmd | len u16 | datos | checksum`.

### Audios de prueba (`pc/pruebas_sin_hardware/audios/`)

| Archivo | Uso | Qué esperar |
|---|---|---|
| `V1_seno_1000Hz_{0,-12,-40}dBFS.wav` | V1 / Tabla 2 | Pico en k = 128 a ≈ 0, −12 y −40 dBFS |
| `V2_seno_1003.9Hz_0dBFS.wav` | V2 | Bins 128 y 129 iguales, 1.42 dB abajo |
| `V3_cuadrada_500Hz.wav` | V3 | Impares a 20·log10(1/k); limitada en banda |
| `V4_alias_{7,9,12}kHz_fs48k.wav` | V4 | 7 → 7 kHz, 9 → 7 kHz, 12 → 4 kHz |
| `V5_ruido_blanco.wav` | — | Piso plano, sin notas |
| `NOTAS_octava5_*.wav`, `NOTAS_barrido_C2_C6.wav`, `AFINACION_La4_desafinado.wav` | Extra B | Notas de la octava 5, barrido del piano y colores de afinación |

## Problemas frecuentes

| Problema | Solución |
|---|---|
| No aparece el puerto | Instalar el driver CP210x/CH340 y probar otro cable USB |
| «No se pudo abrir el puerto» / «Acceso denegado» | Cerrar el Serial Monitor, la GUI u otro programa que use el puerto |
| Espectro plano con el micrófono | Seguir el diagnóstico de [EXTRA_A_HARDWARE.md](docs/EXTRA_A_HARDWARE.md) (¿el op-amp está alimentado por los pines 8 y 4?) |
| El osciloscopio no muestra nada | El ESP32 tiene un firmware anterior: súbelo de nuevo |
| Nota equivocada | Ajustar el «Umbral mínimo» en la GUI; acercar la fuente de sonido |
