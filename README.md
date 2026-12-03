# Práctica 2: analizador de espectro en tiempo real con ESP32

**Señales y Sistemas** · Posgrado en Electrónica y Telecomunicaciones, CICESE · Jose Alberto Peralta Escobedo · Entrega: 2 de diciembre de 2026

El ESP32 adquiere la señal con su ADC en modo continuo (DMA) a f<sub>s</sub> = 16 kHz, calcula cada 50 ms una FFT de N = 2048 puntos con ventana de Hann, expresa la magnitud en dBFS, la cuantifica a 8 bits y la envía a la PC con el protocolo de la Tabla 3. En la PC, un receptor en Python sincroniza las tramas, detecta pérdidas y grafica el espectro en tiempo real.

Extras: etapa analógica con micrófono electret y filtro antialiasing Sallen-Key (Extra A), identificación de notas de la octava 5 (Extra B) y demostración del criterio de Nyquist con f<sub>s</sub> variable.

## Estructura

```
├── platformio.ini            configuración del proyecto (PlatformIO)
├── src/                      ACTIVIDAD 1: firmware del ESP32
│   ├── main.cpp              adquisición (ADC + DMA, tramas de 2048 con salto de 800),
│   │                         tres tareas de FreeRTOS con colas, transmisión (Tabla 3)
│   ├── dsp.h                 Pasos 1-7: quitar DC, Hann, FFT, magnitud, dBFS, saturar, 8 bits
│   └── extras.h              (extra) diagnóstico: voltímetro y osciloscopio
├── pc/                       ACTIVIDAD 2: programas de la PC
│   ├── actividad2_receptor/
│   │   ├── receptor_basico.py    receptor mínimo: solo los incisos 5.2 a-e
│   │   └── protocolo.py          protocolo que usa la interfaz completa
│   ├── analizador.py         interfaz completa: receptor + extras
│   ├── extra_b_notas/        EXTRA B: detección de notas
│   ├── extra_a_diagnostico/  EXTRA A: diagnóstico del circuito analógico
│   ├── pruebas_sin_hardware/ señales de prueba (WAV y generador)
│   ├── capturas/             capturas de espectro, resultados de V5 y validación V1–V4
│   └── images/               capturas de la detección de notas
└── evidencia/                cuestionario manuscrito y fotos del montaje
```

## Correspondencia con lo solicitado

| Requisito | Dónde |
|---|---|
| 5.1 a) Adquisición con `adc_continuous` + DMA a 16 kHz, tramas de 2048 con 800 nuevas | `src/main.cpp`: `adc_open()`, `task_acquisition()`, `push()` |
| 5.1 b) Quitar DC, Hann, FFT, dBFS, 8 bits | `src/dsp.h`: `SpectrumEngine::process()` |
| 5.1 c) Transmisión según la Tabla 3; única tarea que usa el puerto serie | `src/main.cpp`: `task_processing()` (cabecera), `task_serial()` (envío) |
| Tres tareas en sus núcleos, comunicadas por colas | `src/main.cpp`: `setup()` |
| 5.2 a–e) Sincronía, `N_BINS`, pérdidas, Ec. (11), gráfica en Hz con eje fijo, pico máximo | `pc/actividad2_receptor/receptor_basico.py` |
| V5) Tiempo de procesamiento, pérdidas y tasa | `pc/capturas/V5_resultado_*.txt` |
| Extra A) Etapa analógica | Reporte, Sección V (esquemático y cálculos); fotos en `evidencia/circuito/` |
| Extra B) Notas de la octava 5 | `pc/extra_b_notas/detector_notas.py`; capturas en `pc/images/` |

## Resultados principales

Prueba V5 de 5 minutos con el micrófono (`pc/capturas/V5_resultado_20261124_161431.txt`):

| Medición | Resultado |
|---|---|
| Duración de la prueba | 300.4 s |
| Tramas recibidas en la PC | 6008 de 6008 esperadas |
| Tramas perdidas (por contador) | 0 |
| Bytes descartados por pérdida de sincronía | 0 |
| Tasa de actualización | 20.001 espectros/s (teórica: 20) |
| Procesamiento por trama en el ESP32 | media 4.880 ms, máximo 4.886 ms (presupuesto: 50 ms, ≈ 10 %) |

Una segunda corrida de 5 minutos (`pc/capturas/V5_resultado_20261203_003559.txt`) dio 0 tramas perdidas, 19.99 espectros/s y 4.881 ms de procesamiento medio.

## Imágenes del proyecto

| Carpeta | Contenido |
|---|---|
| [`pc/capturas/validacion_V1_V4/figuras/`](pc/capturas/validacion_V1_V4/figuras/) | Figuras de las pruebas V1–V4 y de la respuesta medida de la etapa analógica (Extra A) |
| [`pc/capturas/gui_V1_V4/`](pc/capturas/gui_V1_V4/) | Capturas de la interfaz durante V1–V4 y la comparación con y sin filtro |
| [`pc/capturas/`](pc/capturas/) | Capturas de espectro tomadas con la interfaz; `capturas.csv` resume el pico de cada una |
| [`pc/images/`](pc/images/) | Detección de notas de la octava 5 (Extra B) |
| [`evidencia/`](evidencia/) | Fotos del montaje y cuestionario manuscrito |

La tabla de resultados de V1–V4 está en [`pc/capturas/validacion_V1_V4/RESULTADOS.md`](pc/capturas/validacion_V1_V4/RESULTADOS.md).

## Hardware y conexiones

| Elemento | Detalle |
|---|---|
| Placa | ESP32 DevKit V1 (ESP32-WROOM-32), entorno `esp32dev` |
| Entrada analógica | **GPIO34** (ADC1, canal 6), 12 bits, atenuación de 12 dB (escala completa ≈ 3.1 V) |
| Puerto serie | USB, **921 600 bps** |
| Etapa analógica (Extra A) | Micrófono electret → preamplificador → filtro antialiasing Sallen-Key → GPIO34 |

`platformio.ini` incluye también un entorno opcional `esp32s3` (ESP32-S3, entrada en GPIO4).

## Cómo ejecutarlo

**Firmware.** Abrir la carpeta en VS Code con PlatformIO y presionar *Upload*. La plataforma (pioarduino 61.04.00, ESP-IDF 6.1) está fijada en `platformio.ini`. Al arrancar, el ESP32 transmite tramas de la Tabla 3 sin necesidad de comandos.

> En Windows, `platformio.ini` usa `cache_dir = C:/pioc` para evitar el límite de 260 caracteres en las rutas al instalar la plataforma. La primera compilación descarga la plataforma y tarda varios minutos.

**PC** (Python 3.10 o posterior):
```bash
pip install -r pc/requirements.txt
python pc/actividad2_receptor/receptor_basico.py COM6   # receptor mínimo (Actividad 2)
python pc/analizador.py                                  # interfaz completa
```

Sustituir `COM6` por el puerto donde aparezca el ESP32 (Administrador de dispositivos en Windows, `/dev/ttyUSB0` en Linux).

En la interfaz: elegir el puerto, **Conectar**, fuente **ADC del ESP32** y **▶ Iniciar**.

**Señales de prueba.** `pc/pruebas_sin_hardware/audios/` contiene los WAV para las pruebas V1–V5, la detección de notas y la demostración de Nyquist. Se regeneran con `python pc/pruebas_sin_hardware/generar_audios.py`.

## Notas técnicas

* **Muestreo:** en el ESP32 clásico el driver no admite menos de 20 kHz; se muestrea a 32 kHz y se promedia cada par de muestras para obtener 16 kHz. Ese promedio es un filtro FIR con \|H(f)\| = \|cos(πf/32 000)\|, descrito en el reporte.
* **Protocolo extra:** además de la trama de la Tabla 3, la interfaz completa puede pedir paquetes de estadísticas (`AA 56`) y de osciloscopio (`AA 57`). Sin comandos, el flujo contiene solo tramas de la Tabla 3.

## Uso de inteligencia artificial

El firmware, el receptor y parte de la redacción se desarrollaron con apoyo del asistente de IA Claude (Anthropic). Las mediciones, la validación experimental y el armado del circuito fueron realizados por el autor.
