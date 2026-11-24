# Validación experimental (V1–V5) y advertencias de interpretación

## 1. Las «Advertencias para la interpretación» del PDF: qué significan y dónde se usan

| Advertencia del PDF | Qué significa | Dónde se tiene en cuenta |
|---|---|---|
| **0 dBFS exacto solo si el tono cae justo en un bin; entre dos bins el pico baja hasta 1.42 dB** | La FFT solo «mira» en frecuencias múltiplo de 7.8125 Hz. Si el tono cae entre dos bins, ninguno lo ve completo y los dos marcan menos (pérdida por *scalloping* de Hann). | **V2** mide justamente esa caída. Al comparar niveles en V1 y V3, usa tonos que caigan en un bin (1000 Hz = k 128, 500 Hz = k 64): si no, cuenta que el pico puede estar hasta 1.42 dB abajo. |
| **Con Hann, un tono puro ocupa ~3 bins** | Es el ancho del lóbulo principal de la ventana: el bin central y sus dos vecinos a −6 dB. No es ruido ni un error. | En las capturas de V1 verás k = 127, 128 y 129 encendidos. El detector de notas exige que un pico sea mayor que **2 vecinos de cada lado** precisamente por eso. |
| **El bin k = 0 carece de significado físico después del Paso 1** | Al restar la media se eliminó la DC, así que lo que quede en el bin 0 es solo residuo numérico. | El receptor básico, la GUI y el detector **ignoran el bin 0** al buscar el pico (`argmax(db[1:]) + 1`). El detector empieza desde el bin 3. |

Escribe estas tres ideas en la discusión de V1 y V2 del reporte: la rúbrica premia «explicar las discrepancias».

---

## 2. Cómo hacer V1–V4 **con el ADC real** sin generador de funciones

El PDF permite, si no hay generador, usar otro dispositivo que genere la señal. **La salida de audífonos de la PC funciona como generador**: la GUI sintetiza el seno o la cuadrada a 48 kHz y la tarjeta de sonido produce la señal analógica.

> ⚠️ **No uses «Audio inyectado por USB» para presentar V1–V4 como mediciones del ADC.** Ese modo manda las muestras por el cable USB y **no pasa por el ADC**: solo comprueba el procesamiento. Puedes usarlo como referencia teórica («así se ve sin ADC»), pero rotúlalo así en el reporte.

### Conexión (directa, sin la etapa del micrófono)

```
Plug de audífonos de la PC
   punta (canal izquierdo) ──‖ 10 µF ──┬────────────► GPIO34
                                       ├── 100 kΩ ── 3V3
                                       └── 100 kΩ ── GND
   manga (tierra)        ──────────────────────────── GND del ESP32
```

* El divisor de 100 kΩ/100 kΩ monta la señal sobre ~1.65 V. El capacitor bloquea la DC de la tarjeta de sonido.
* En el capacitor electrolítico, la **raya (−) va hacia la PC** (el lado de 0 V de DC) y la pata + hacia GPIO34 (1.65 V).
* La PC y el ESP32 comparten tierra por el USB, así que no hace falta más.
* **Volumen:** empieza al 20–30 %. En la GUI activa «Osciloscopio + voltímetro»: el **DC** debe marcar ≈ 1.65 V y la señal **no debe recortarse** (el diagnóstico avisa «Recorte»). Para V1 a 0 dBFS ajusta el volumen hasta que el osciloscopio marque «seno ≈ 0 dBFS» sin recorte. En la práctica conviene trabajar entre −6 y −3 dBFS.
* Esta conexión **no tiene filtro antialiasing**: es justo lo que necesita V4.

### En la GUI

1. Fuente **«ADC del ESP32»**. Marca **«Osciloscopio + voltímetro»** y **«🔈 reproducir la señal… por la salida de audio de la PC»**.
2. Arriba elige **«Generador de funciones»** (forma, frecuencia y amplitud) o un **WAV** de `pruebas_sin_hardware/audios/`.
3. Presiona **▶ Iniciar** y guarda cada caso con **📷 Guardar captura**: se guardan un PNG y un CSV en `pc/capturas/`, más una fila en `capturas.csv`.

---

## 3. Qué medir y qué debe salir (teoría)

> Corrección propia del ESP32 clásico: el firmware muestrea a 32 kHz y promedia pares. Ese promedio atenúa por |cos(π f / 32 000)|: **−0.04 dB a 1 kHz, −2.2 dB a 7 kHz, −2.6 dB a 7.5 kHz, −4.0 dB a 9 kHz y −8.3 dB a 12 kHz** (la atenuación se aplica a la frecuencia **real**, antes del aliasing). Úsalo para explicar diferencias en V3 y V4.

### V1: tono centrado en un bin (1000 Hz)

* **Teoría:** pico en **k = 128 = 1000.0 Hz**. Su nivel en dBFS debe ser 20·log₁₀(A/2048), donde A es la amplitud aplicada en cuentas del ADC. Los vecinos (127 y 129) quedan a −6.02 dB.
* **Cómo medir la amplitud aplicada:** el osciloscopio de la GUI muestra «seno ≈ X dBFS». Lo calcula en el **dominio del tiempo** con la forma de onda cruda (A = √2·RMS en cuentas). Compáralo con el pico del **espectro**: son dos mediciones independientes del mismo seno.
* **Diferencia esperada:** de 0 a 0.5 dB. La cuantificación trunca hasta 0.47 dB, y Hann con N−1 da −0.004 dB (por eso un seno de plena escala da q = 254, no 255).
* Haz 3 amplitudes (por ejemplo −3, −12 y −40 dBFS) para reproducir la Tabla 2.

| Amplitud por osciloscopio (dBFS) | Pico en el espectro (dBFS) | Bin | Diferencia |
|---|---|---|---|
| | | | |

### V2: tono entre dos bins (1003.9 Hz, k = 128.5)

* **Sin cambiar el volumen ni la amplitud** respecto a V1, cambia solo la frecuencia a 1003.9 Hz.
* **Teoría:** los bins 128 y 129 quedan **iguales** y **1.42 dB** abajo del pico de V1 (1.43 dB con la ventana N−1 del PDF). Los bins 127 y 130 quedan a −15.4 dB.
* Con escalones de 0.47 dB, espera medir entre 0.9 y 1.9 dB de caída.
* **Ya verificado en la placa** (por bocina y micrófono): los bins 128 y 129 quedaron idénticos. Repite la medición con el cable directo para tener el nivel exacto.

### V3: onda cuadrada de 500 Hz

* **Teoría (serie de Fourier):** solo hay **armónicos impares**, con amplitud 1/k respecto a la fundamental:

| Armónico k | Frecuencia | Teoría 20·log₁₀(1/k) | Corrección por el promedio de pares | Esperado |
|---|---|---|---|---|
| 1 | 500 Hz | 0 dB | 0 | 0 dB |
| 3 | 1500 Hz | −9.54 dB | −0.1 | −9.6 dB |
| 5 | 2500 Hz | −13.98 dB | −0.3 | −14.3 dB |
| 7 | 3500 Hz | −16.90 dB | −0.5 | −17.4 dB |
| 9 | 4500 Hz | −19.08 dB | −0.9 | −20.0 dB |
| 2, 4, 6… | 1, 2, 3 kHz | ausentes (−∞) | | muy abajo |

* **Discusión interesante:** el generador produce armónicos hasta 20 kHz. Los que pasan de 8 kHz se **doblan** (aliasing) y, con 500 Hz a fs = 16 kHz, el armónico k aparece en 500·(32 − k): **cae justo encima de otro armónico impar**. Por ejemplo, el 17.º (8.5 kHz) cae sobre el 15.º (7.5 kHz). Por eso los armónicos altos (11.º en adelante) se desvían más de la teoría. Compara sobre todo del 3.º al 9.º y explica los demás con el aliasing.
* **Ya verificado en la placa:** los armónicos pares quedaron 28–32 dB abajo (ausentes) y los impares presentes. Los niveles por bocina salen deformados por la respuesta acústica; con el cable directo deben acercarse a la tabla.

### V4: aliasing (7, 9 y 12 kHz)

* Usa la conexión **directa** (sin Sallen-Key) y el **generador** de la GUI a la misma amplitud (por ejemplo −6 dBFS en el osciloscopio con 1 kHz).

| Tono aplicado | Aparece en | Bin | Nivel esperado (rel. al aplicado) |
|---|---|---|---|
| 7 kHz | 7 kHz | 896 | −2.2 dB (promedio de pares) |
| 9 kHz | **7 kHz** | 896 | −4.0 dB |
| 12 kHz | **4 kHz** | 512 | −8.3 dB |

* **Explicación:** f_alias = |f − 16 000| (ver P5). El 9 kHz es **indistinguible** del 7 kHz: por eso el filtro antialiasing tiene que ir **antes** del ADC.
* **Para el Extra A:** repite V4 **pasando la señal por el Sallen-Key** (fc ≈ 2.3 kHz). Los tres tonos deben bajar mucho más: un filtro de 2.º orden cae unos 40 dB por década; a 9 kHz se esperan unos −24 dB más que sin filtro. La rúbrica del Extra A pide esa comparación «con y sin filtro».

### V5: desempeño temporal

* Botón **«⏱ Prueba V5 automática (5 min)»** en la GUI. Guarda `capturas/V5_resultado_<fecha>.txt`.
* **Ya medido en la placa:** procesamiento de **4.9 ms de media y 5.1 ms de máximo** por trama (de 50 ms disponibles, ~10 % de un núcleo), **0 tramas perdidas**, **20 espectros/s**. Corre la prueba completa de 5 min para el reporte.
* Discute: el procesamiento usa ~10 % del tiempo disponible y el enlace serie ~22 % (P4). Hay margen de sobra.

---

## 4. Respuesta en frecuencia de la etapa analógica (Extra A)

La rúbrica pide la respuesta en frecuencia **medida**. Sin generador:

1. Conecta la salida de audífonos a la **entrada del preamplificador** (en lugar del micrófono) **a través de un divisor fuerte**, porque la ganancia es ×213. Por ejemplo, 10 kΩ en serie y 47 Ω a GND en la entrada de C1 dan una atenuación de ~1/214.
2. Con el generador de la GUI (seno, amplitud fija) recorre 100, 200, 500, 1000, 2000, 3000, 4000, 6000 y 8000 Hz y anota el nivel del pico (dBFS).
3. Respuesta = nivel(f) − nivel(1 kHz). Compárala con la teoría del Sallen-Key (fc ≈ 2.3 kHz, Q ≈ 0.74) y con el corte de graves de C1·Rg1 (≈ 3.4 Hz).
4. Para frecuencias altas resta la corrección del promedio de pares (tabla de arriba).

---

## 5. Resultados ya obtenidos con la placa (para tu referencia)

| Prueba | Resultado medido | Teoría |
|---|---|---|
| 1 kHz por bocina | k = 128 (1000.0 Hz), vecinos −5.9 dB | k = 128, vecinos −6.02 dB |
| 1003.9 Hz por bocina | bins 128 y 129 iguales | iguales, −1.42 dB |
| Cuadrada 500 Hz por bocina | pares −28/−32 dB, impares presentes | pares ausentes |
| Flujo sin comandos | solo tramas de la Tabla 3, 20/s, 0 perdidas | Tabla 3, 20/s |
| Procesamiento por trama | 4.9 ms media / 5.1 ms máx. | < 50 ms |
| Notas, octava 5 (bocina → micrófono) | 12/12, ≤ 0.57 s | ≥ 6/12, < 1 s |

Los **niveles** por bocina y micrófono no sirven para V1–V3, porque la respuesta acústica los deforma. Para eso usa el cable directo.
