# Validación V1–V4: resultados medidos con la placa

Medido el 2 de diciembre de 2026 con el ESP32 en COM5 (firmware actual, f<sub>s</sub> = 16 kHz, N = 2048, Hann).
Cada caso promedia 60 espectros (3 s, promedio en potencia). **0 tramas perdidas** en todos los casos;
procesamiento en el ESP32: 4.83 ms de media y 4.89 ms de máximo por trama.

Se midió de dos formas:

* **ADC del ESP32 (medición real):** la bocina de la PC (volumen de Windows al 100 %) reproduce la señal,
  y el micrófono electret, el preamplificador y el filtro Sallen-Key la llevan a GPIO34. Así se valida la cadena
  completa (ADC + DMA + procesamiento). Los niveles absolutos dependen de la respuesta acústica de la
  bocina, el cuarto y el micrófono. Por eso los niveles se comparan **en relación** con los de la misma
  medición, o con la amplitud que el osciloscopio de diagnóstico mide en el dominio del tiempo.
* **Audio inyectado por USB (referencia, sin ADC):** los WAV de `pruebas_sin_hardware/audios/` se envían
  como muestras al ESP32, que les aplica la misma cadena de procesamiento. Esto comprueba el
  procesamiento con amplitudes exactas, pero **no pasa por el ADC**. En el reporte debe rotularse así.

Las figuras están en `figuras/` (PNG a 200 dpi y PDF vectorial para LaTeX). Los datos de cada caso están en `datos/`
(`*_espectro.csv` con el espectro promedio y la última trama; `*.npz` con todas las tramas y la forma de onda).
Para repetir las mediciones, cerrar la GUI y ejecutar `python scripts/medir.py` y luego `python scripts/figuras.py`.

## V1: tono centrado en un bin (1000 Hz, k = 128)

Figuras: `V1_ADC_1000Hz`, `V1_linealidad`, `V1_USB_referencia`.

| Nivel aplicado | Pico ADC (dBFS), k = 128 | Relativo a 0 dB | Vecinos k = 127/129 (rel. al pico) | Pico USB (dBFS) |
|---|---|---|---|---|
| 0 dB   | −29.6 | 0.0   | −6.2 / −6.2 | −0.47 (aplicado 0 dBFS) |
| −6 dB  | −35.8 | −6.2  | −6.0 / −6.0 | — |
| −12 dB | −41.9 | −12.3 | −5.8 / −5.8 | −12.24 (aplicado −12 dBFS) |
| −24 dB | −54.0 | −24.4 | −6.1 / −6.0 | — |
| −40 dB | −69.8 | −40.2 | −5.9 / −5.7 | −40.47 (aplicado −40 dBFS) |

* El pico cae siempre en **k = 128 = 1000.0 Hz**. El ADC sigue el nivel aplicado con una pendiente de 1
  (error ≤ 0.4 dB en 40 dB de rango). Los vecinos quedan a −6 dB, el lóbulo principal de Hann (teoría −6.02 dB).
* Con la entrada de 0 dB, el osciloscopio midió −29.5 dBFS en el dominio del tiempo y el espectro dio −29.6 dBFS:
  son dos mediciones independientes y coinciden en 0.1 dB.
* USB: 0 dBFS da −0.47 dBFS (q = 254, no 255). La diferencia se explica por la cuantificación a 8 bits
  (escalón de 0.47 dB) y por la ventana con denominador N−1.

## V2: tono entre dos bins (1003.9 Hz, k = 128.5)

Figura: `V2_entre_bins`.

| | Bins 128 y 129 | Caída respecto a V1 | Bins 127 y 130 (rel. a 128) |
|---|---|---|---|
| ADC | −29.2 y −29.2 dBFS (**iguales**) | **−1.6 dB** (*) | −14.0 / −14.1 dB |
| USB | −1.88 y −1.88 dBFS (**iguales**) | **−1.41 dB** | −13.65 dB |
| Teoría | iguales | −1.42 dB | −14.0 dB |

(*) La bocina no entrega la misma amplitud a 1000 y a 1003.9 Hz. El osciloscopio midió −29.5 dBFS para V1
y −27.5 dBFS para V2, así que la comparación directa de picos (−29.6 contra −29.2 dBFS) no sirve.
Por eso la caída se calcula respecto a la amplitud en el tiempo: pico − amplitud = −0.1 dB (V1) y −1.7 dB (V2),
lo que da una pérdida por *scalloping* de 1.6 dB. El resultado está dentro del intervalo esperado
(0.9–1.9 dB, por los escalones de 0.47 dB).

## V3: onda cuadrada de 500 Hz (armónicos en k = 64·h)

Figuras: `V3_cuadrada_500Hz`, `V3_armonicos`, `formas_de_onda_GPIO34`.

Nivel de cada armónico relativo a la fundamental (dB):

| Armónico | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| Teoría 20·log₁₀(1/h) | 0 | ausente | −9.54 | ausente | −13.98 | ausente | −16.90 | ausente | −19.08 |
| USB (sin ADC) | 0 | −119.5 | −9.9 | −119.5 | −14.1 | −119.5 | −16.9 | −119.5 | −19.3 |
| ADC (bocina → mic) | 0 | −35.4 | +3.3 | −36.9 | −1.4 | −47.2 | −15.2 | −41.7 | −20.7 |

* USB: los impares coinciden con la serie de Fourier (±0.4 dB) y los pares quedan en el piso (−120 dBFS).
* ADC: los armónicos **pares quedan 35–47 dB abajo** y los **impares aparecen** en 500, 1500, 2500… Hz.
  Los niveles relativos no siguen 1/h porque la respuesta de la bocina y del micrófono no es plana: la bocina
  pequeña reproduce mal 500 Hz y refuerza 1.5–2.5 kHz. Por encima de ~2.3 kHz además actúa el Sallen-Key.
  La forma de onda en GPIO34 (`formas_de_onda_GPIO34`) muestra que la cuadrada llega deformada por esa respuesta.
  Para comparar los niveles con 1/h se necesita el cable directo de la salida de audio a GPIO34 (sin la etapa del micrófono).

## V4: aliasing (7, 9 y 12 kHz)

Figuras: `V4_alias_ADC`, `V4_alias_USB`.

| Tono aplicado | Debe aparecer en | USB (sin ADC), WAV a −6 dBFS | ADC (bocina → mic → Sallen-Key) | Atenuación con ADC rel. a 1 kHz |
|---|---|---|---|---|
| 7 kHz  | 7 kHz (k = 896) | k = 896, −6.1 dBFS | k = 896, −58.9 dBFS (piso −88.9) | −29.3 dB |
| 9 kHz  | **7 kHz** (k = 896) | k = 896, −6.1 dBFS | **k = 896, −65.3 dBFS** | −35.7 dB |
| 12 kHz | **4 kHz** (k = 512) | k = 512, −6.1 dBFS | k = 512, −86.9 dBFS (piso −88.4): no se distingue | < −57 dB |

* **Con el ADC real, el tono de 9 kHz aparece en 7000.0 Hz**, el mismo bin que un tono real de 7 kHz:
  f<sub>alias</sub> = |9000 − 16 000| = 7000 Hz. Sin saber qué se aplicó, ambos espectros no se pueden distinguir.
* En esta medición la señal pasa por el **Sallen-Key** (f<sub>c</sub> ≈ 2.3 kHz), que atenúa los tonos 29–36 dB.
  A 12 kHz el filtro, junto con la respuesta de la bocina, deja el alias de 4 kHz por debajo del piso de ruido.
  Esto muestra para qué sirve el filtro antialiasing (Extra A, caso «con filtro»).
* USB: el WAV de 48 kHz se remuestrea a 16 kHz tomando una muestra de cada tres, sin filtro, y los alias salen en
  la frecuencia exacta y con todo su nivel. No incluye la atenuación del promedio de pares del ADC (−2.2 dB a 7 kHz,
  −4.0 dB a 9 kHz, −8.3 dB a 12 kHz) porque no pasa por el ADC.
* Los picos pequeños de 1, 3 y 5 kHz en `V4_alias_USB` (−75 a −100 dBFS) vienen de la interpolación del WAV.
  Están entre 70 y 95 dB debajo del tono.

## Pendiente (requiere cablear)

El caso «sin filtro» de V4 y los niveles exactos de V1 a 0 dBFS y de V3 necesitan el cable directo de la salida de
audífonos a GPIO34 (capacitor de 10 µF y divisor de 100 kΩ/100 kΩ, ver la sección 2 de la guía de validación).
Las mediciones de este documento se hicieron con el montaje actual (micrófono + Sallen-Key).
