# Auditoría: ¿el código cumple lo que pide la práctica? ¿Hay trampas?

Revisión punto por punto contra el PDF, con todo lo que se adaptó, se agregó o falta. Úsala para preparar la defensa oral: si te preguntan por cualquiera de estos puntos, aquí está la respuesta.

## 1. Lo que cumple tal como se pide

| Requisito | Cómo se cumple | Evidencia |
|---|---|---|
| ADC continuo con `adc_continuous` y DMA | `adc_open()` y `task_acquisition()` en `main.cpp` | Tono de 1 kHz real → pico exacto en 1000.0 Hz |
| Tramas de 2048 con 800 nuevas (traslape 1248), 20 espectros/s | `push()` en `main.cpp` | 20 tramas/s medidas en la PC |
| Quitar DC, Hann (Ec. 2 con N−1), FFT de 2048, magnitud, dBFS con Xref = 2²⁰, saturación [−120, 0], 8 bits con truncamiento | `dsp.h`, Pasos 1–7 | `dsp.h` compilado en la PC = NumPy (diferencia 0 cuentas) |
| Trama de la Tabla 3 (AA 55, contador u16, N_BINS u16, 1024 bytes, little-endian) | `task_processing()` | El receptor básico decodifica el flujo real |
| 3 tareas en sus núcleos, comunicadas con colas; una sola usa el puerto serie | `setup()`, colas `q_raw*`/`q_tx*` | Código |
| Tiempos y pérdidas medidos en el firmware | `esp_timer` en `task_processing()`, contador de tramas | 4.9 ms media / 5.1 ms máx., 0 perdidas |
| Receptor: sincronía, N_BINS, pérdidas, Ec. 11, gráfica en Hz con Y fijo, pico máximo | `receptor_basico.py` (mínimo) y `analizador.py` (completo) | Probado con la placa |
| Extra B: notas de la octava 5 en < 1 s | `detector_notas.py` | 12/12 en la placa real, ≤ 0.57 s |

## 2. Adaptaciones obligadas por el hardware (decláralas en el reporte)

1. **32 kHz con promedio de pares, en lugar de 16 kHz directos.** El driver `adc_continuous` del **ESP32 clásico** no permite menos de 20 kHz (`SOC_ADC_SAMPLE_FREQ_THRES_LOW = 20000`). El resultado son 16 000 muestras/s constantes, pero el promedio actúa como un filtro suave (−2.2 dB a 7 kHz, −4 dB a 9 kHz). Está documentado y se usa para explicar V3 y V4. En un ESP32-S3 el firmware muestrea directo a 16 kHz (`ADC_DECIM = 1`).
2. **Puerto serie por puente USB-UART (CP2102), no USB-CDC nativo.** El ESP32 clásico no tiene USB nativo; el chip CP2102 de la placa hace el papel. La velocidad es la misma, 921 600 bps.
3. **FFT propia en lugar de una biblioteca (esp-dsp).** El PDF recomienda un microcontrolador «con bibliotecas de soporte para la FFT», pero no obliga a usarlas. La FFT radix-2 propia calcula exactamente la Ec. (3) y está verificada contra NumPy. Ventaja para la defensa: puedes explicar cada línea (ver [PASOS.md](PASOS.md), Paso 3).
4. **Guarda numérica `QUANT_GUARD = 0.001` en la cuantificación.** Corrige errores de redondeo de `float` (−40.000 dB calculado como 169.9999). Cambia el resultado en 0.0005 dB, mil veces menos que un escalón.
5. **Tabla 2, primera fila:** un seno de plena escala da **q = 254**, no 255. No es un error del código: con la ventana de la Ec. (2) (denominador N−1) la ganancia coherente es 0.49976, no 0.5 exacto, y el pico queda en −0.004 dB; al truncar da 254. Además el ADC solo llega a +2047, no a +2048. Menciónalo como discrepancia explicada.

## 3. Extras que NO pide la práctica (separados y marcados)

Ninguno altera la cadena obligatoria. Todos están marcados con `EXTRA` en el código o separados en sus propias carpetas.

| Extra | Archivo | Para qué | Cuidado |
|---|---|---|---|
| Audio inyectado por USB | `main.cpp` (bloques EXTRA), `pc/pruebas_sin_hardware/` | Probar el procesamiento sin micrófono | **No pasa por el ADC.** No presentes esas capturas como mediciones del ADC. |
| Estadísticas (AA 56) y osciloscopio (AA 57) | `src/extras.h`, `pc/extra_a_diagnostico/` | Medir tiempos y diagnosticar el circuito | El ESP32 **solo** los envía si la GUI lo pide. Sin comandos, el flujo contiene solo tramas de la Tabla 3. |
| fs variable (1–40 kHz, valor libre) para la demostración de Nyquist | `main.cpp` (`plan_for`, `CMD_SET_FS`), selector en la GUI | Mostrar fs por encima, justo en y por debajo de 2B ([NYQUIST.md](NYQUIST.md)) | Al arrancar fs = 16 kHz (Tabla 1). Fuera de 16 kHz no hay promedio de pares (muestreo puro). La trama de la Tabla 3 no cambia; el receptor básico asume 16 kHz. |
| Generador por la salida de audio de la PC | `pc/pruebas_sin_hardware/salida_audio.py` | V1–V4 con el ADC real sin generador | Es una señal analógica real; el PDF permite «otro dispositivo que genere la señal». |

## 4. Corrección hecha en esta revisión

**Antes**, el ESP32 no transmitía nada hasta recibir un comando START, y mezclaba paquetes de estadísticas en el flujo. Con un receptor que solo «abre el puerto y sincroniza», como el que describe el PDF y el que podría usar el profesor, **no habrían llegado tramas**. **Ahora** transmite tramas de la Tabla 3 desde el arranque, y los extras solo salen si la GUI los pide. Verificado: con el puerto abierto sin enviar nada llegan solo tramas AA 55, 20 por segundo, sin pérdidas.

## 5. ¿Hubo «trampas» en las pruebas?

* **Pruebas sin hardware** (`tests/test_pipeline.py`, secciones 1–4): usan una réplica del firmware en NumPy y audios sintéticos. **Prueban la lógica, no el hardware**, y así se rotulan. Que pasen no demuestra que el ADC funcione.
* **Detección de notas:** los audios de prueba los generé yo, así que podrían favorecer al algoritmo. Por eso también se evalúa con **grabaciones reales**: audio por la bocina de la laptop → micrófono electret → ESP32 (`tests/datos_reales/`). Resultado real: octava 5 **12/12**, octavas 3–6 37/37; **octava 2: 0/12**. Ese 0/12 no se maquilla: la bocina de la laptop no reproduce menos de unos 130 Hz.
* **El detector se ajustó con esas grabaciones** (penalización de picos no explicados). Es un ajuste legítimo, pero mide su desempeño final con la prueba del profesor, no solo con estos audios.
* **Nada de V1–V5 está «inventado» en el reporte:** las cifras de la sección 5 de [VALIDACION.md](VALIDACION.md) son mediciones reales hechas en esta sesión. Las tablas de V1–V4 con el cable directo **las tienes que llenar tú**.

## 6. Lo que falta y solo puedes hacer tú

- [ ] Capturas de V1–V4 con la conexión directa a GPIO34 (ver [VALIDACION.md](VALIDACION.md)).
- [ ] V5 completa (5 min) con el botón automático.
- [ ] Extra A: respuesta en frecuencia medida y V4 con y sin filtro.
- [ ] Reporte (12 páginas como máximo): introducción, diagrama de bloques, cuestionario ([CUESTIONARIO.md](CUESTIONARIO.md)), firmware y receptor ([PASOS.md](PASOS.md)), resultados V1–V5 con discusión, conclusiones y referencias.
- [ ] Ensayar la defensa: cada integrante debe poder explicar y **modificar** el código (por ejemplo, cambiar HOP o el rango de dB y predecir qué pasa).
