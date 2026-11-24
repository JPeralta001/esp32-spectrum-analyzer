# Cuestionario previo (P1–P5)

Respuestas con el desarrollo completo. Redáctalas con tus palabras en el reporte; la rúbrica pide que estén **correctas y justificadas**.

---

## P1. Resolución en frecuencia Δf = fs/N y duración de una trama

**Resolución:**

  Δf = fs / N = 16 000 Hz / 2048 = **7.8125 Hz**

Es la separación entre dos bins consecutivos de la FFT: el bin k representa la frecuencia f_k = k · 7.8125 Hz (Ec. 4).

**Duración de una trama de análisis:**

  T = N / fs = 2048 / 16 000 Hz = **0.128 s = 128 ms**

**Justificación:** la resolución es el inverso de la duración de la trama (Δf = 1/T = 1/0.128 s = 7.8125 Hz). Para distinguir mejor dos frecuencias cercanas hay que observar la señal durante más tiempo.

**Nota sobre el traslape:** cada trama dura 128 ms, pero entre tramas solo avanzan 800 muestras: 800/16 000 = **50 ms**. Por eso hay 20 espectros por segundo aunque cada uno abarque 128 ms; tramas consecutivas comparten 1248 muestras.

---

## P2. ¿En qué bin aparece un tono de 1 kHz? ¿Y uno de 1003.9 Hz?

**1000 Hz:**

  k = f / Δf = 1000 / 7.8125 = **128** (exacto)

El tono cae **justo en el bin 128**. Con un seno de plena escala, el bin 128 marca **0 dBFS**. Con la ventana de Hann, los bins 127 y 129 quedan a **−6.02 dB** (la mitad de la amplitud) y del 126 hacia abajo y del 130 hacia arriba casi no hay energía. Es decir, el tono ocupa unos **3 bins**: es el ancho del lóbulo principal de Hann, no un error.

**1003.9 Hz:**

  k = 1003.9 / 7.8125 = **128.5** (justo entre dos bins)

El tono cae a la mitad entre los bins 128 y 129, así que su energía se reparte **por igual entre los dos**. Ambos quedan **1.42 dB por debajo** del nivel real. Esa es la **pérdida por *scalloping*** de Hann: la respuesta de la ventana a media distancia de un bin vale |W(0.5)| = 0.849, y 20 log₁₀(0.849) = −1.42 dB. Los bins 127 y 130, a 1.5 bins del tono, quedan a unos −15.4 dB.

**Qué se espera observar:**

| Tono | Bin(s) del pico | Nivel del pico (seno a 0 dBFS) | Forma |
|---|---|---|---|
| 1000 Hz | 128 | 0 dBFS | 1 bin alto, vecinos a −6 dB |
| 1003.9 Hz | 128 **y** 129 | −1.42 dBFS en ambos | 2 bins iguales, «meseta» |

Esto es lo que se verifica en V1 y V2. Medido con el ADC real (tono por la salida de audio de la PC): 1000 Hz cayó en k = 128 con vecinos a −5.9 dB, y 1003.9 Hz quedó repartido por igual entre los bins 128 y 129.

---

## P3. ¿Cuántos dB representa un paso de cuantificación de 8 bits?

El rango de [−120, 0] dB se reparte entre 256 valores (0 a 255), es decir, en **255 intervalos**:

  Δq = (D_max − D_min) / 255 = 120 dB / 255 ≈ **0.47 dB**

**Justificación:** q = 0 corresponde a −120 dB y q = 255 a 0 dB (Ec. 9). Como se trunca con ⌊·⌋, el error de cuantificación queda entre 0 y 0.47 dB. Por ejemplo, −12.04 dB → q = 229 → la PC reconstruye −12.24 dB, con un error de 0.19 dB < Δq (Tabla 2). Es mucho menos de lo que el ojo distingue en una gráfica de 120 dB.

---

## P4. Tasa de bits del enlace. ¿Bastaría 115 200 bps?

  Tasa = 20 tramas/s × 1030 bytes/trama × 10 bits/byte = **206 000 bps**

Los **10 bits por byte** vienen del formato UART: 1 bit de inicio + 8 de datos + 1 de parada.

**¿Bastan 115 200 bps? No.** Se necesitan 206 000 bps, casi el doble (206 000 / 115 200 ≈ 1.79). A 115 200 bps solo cabrían 115 200 / 10 300 ≈ **11 tramas/s**: se perderían unas 9 de cada 20, o se acumularía un retraso creciente.

A **921 600 bps** (lo que pide la Tabla 1) el enlace va al 206 000 / 921 600 ≈ **22 %** de su capacidad: sobra un margen de ~4.5×.

---

## P5. Un tono de 9 kHz sin filtrar entra al ADC. ¿Dónde aparece?

Aparece en **7 kHz** (bin 896).

**Justificación (aliasing):** el muestreo a fs = 16 kHz solo representa sin ambigüedad las frecuencias de 0 a fs/2 = **8 kHz** (Nyquist). Al muestrear, un seno de frecuencia f produce exactamente las mismas muestras que uno de |f − m·fs| para cualquier entero m:

  sin(2π · 9000 · n/16 000) = sin(2π · (9000 − 16 000) · n/16 000) = −sin(2π · 7000 · n/16 000)

Así que las muestras de 9 kHz son **idénticas** a las de un tono de 7 kHz: el espectro lo muestra en

  f_alias = |9000 − 16 000| = **7000 Hz** → k = 7000 / 7.8125 = **896**

Es un «reflejo» respecto de fs/2: 9 kHz está 1 kHz arriba de 8 kHz y aparece 1 kHz abajo.

**Para V4:**

| Tono real | Aparece en | Razón |
|---|---|---|
| 7 kHz | 7 kHz | < fs/2: sin aliasing |
| 9 kHz | **7 kHz** | 16 − 9 = 7: indistinguible del de 7 kHz |
| 12 kHz | **4 kHz** | 16 − 12 = 4 |

Por eso se necesita un **filtro antialiasing** analógico (el Sallen-Key del Extra A) **antes** del ADC: después de muestrear ya no hay forma de separar un 9 kHz real de un 7 kHz real.
