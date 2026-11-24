# Demostración del criterio de Nyquist (fs variable)

> **EXTRA**: la práctica fija fs = 16 kHz y así arranca siempre el ESP32. Este modo sirve para la demostración que pidió el profesor: qué pasa con fs **por encima** de 2 veces el ancho de banda, **justo** en 2 veces y **por debajo**.

## La idea en una línea

Una señal cuya frecuencia más alta es **B** (su *ancho de banda*) solo se puede reconstruir si se muestrea a **fs > 2B**. La mitad de fs, **fs/2**, es la **frecuencia de Nyquist**: lo más alto que el sistema «ve» bien.

| Caso | Qué pasa | Qué se ve en el espectro |
|---|---|---|
| **fs > 2B** (por encima) | Todo bien | Cada componente aparece en su frecuencia real |
| **fs = 2B** (justo en el límite) | Caso frontera: exactamente **2 muestras por ciclo** | La amplitud depende de la **fase**: si las muestras caen en los cruces por cero, el tono **desaparece**; si caen en los picos, se ve completo. Además cae en el bin 1024 (fs/2), que no se transmite, y solo se ve su borde en el bin 1023 |
| **fs < 2B** (por debajo) | **Aliasing** | La componente de frecuencia f aparece en **\|f − m·fs\|** (el múltiplo m más cercano): se «dobla» respecto de fs/2 como en un espejo |

## Cómo usarlo en la GUI

1. Caja **«Frecuencia de muestreo (Nyquist)»**: escribe cualquier fs entre 1000 y 40 000 Hz y presiona Enter (o usa las flechas). El botón **«16 kHz (práctica)»** regresa al valor de la Tabla 1. El eje X de la gráfica pasa a ir de 0 a fs/2 y Δf = fs/2048 se ajusta solo.
2. Con el **generador** en *Sinusoide*, la caja dice en verde, amarillo o rojo si el tono está **por debajo, justo en o por encima de fs/2**, y **dónde debe aparecer** si hay aliasing. Así comparas la predicción con lo que muestra la gráfica.
3. La señal puede entrar de dos formas:
   * **Con el ADC real** (lo que vale como experimento): fuente «ADC del ESP32» + casilla 🔈 (la PC reproduce el tono por la bocina o la salida de audífonos).
   * **Sin hardware**: fuente «Audio inyectado por USB». Las muestras se generan directamente a la fs elegida.

**Qué cambia en el ESP32 en estos modos:** se muestrea a D·fs (lo mínimo que permite el driver) y se toma **1 de cada D muestras sin promediar**, para que el aliasing se vea «puro». A 16 kHz sigue el modo de la práctica (32 kHz con promedio de pares). El salto entre tramas es fs/20, así que siempre llegan 20 espectros por segundo.

Dos detalles del hardware que se resolvieron al implementar esto (por si el profesor pregunta):
* **Orden de las muestras.** En el ESP32 clásico el DMA del ADC entrega las muestras en pares intercambiados (n+1, n, …), porque pasa por el periférico I2S. Al tomar 1 de cada D muestras con D impar, esto producía un pico falso en **fs/2 − f**. El firmware recorre las muestras en orden cronológico (`i ^ I2S_PAIR_SWAP`), y el pico falso bajó de −27 dB a −65 dB.
* **Cambio de fs.** Al cambiar fs, el driver del ADC se cierra y se vuelve a abrir desde cero (`adc_close` / `adc_open`). Reconfigurar el mismo driver ya detenido dejaba, en algunos cambios, el DMA sin entregar datos.

## ¿Qué señales sirven y para qué?

### 1. Un tono fijo y cambiar fs: la más clara

Generador: **Sinusoide de 3000 Hz** (B = 3 kHz, así que 2B = 6 kHz). Cambia fs:

| fs | ¿fs > 2B? | Se ve en | Comprobado en la placa (ADC real) |
|---|---|---|---|
| 32 kHz | sí (32 > 6) | 3000 Hz | ✓ 3000.0 Hz |
| 16 kHz | sí | 3000 Hz | ✓ 3000.0 Hz |
| 8 kHz | sí (8 > 6) | 3000 Hz | ✓ 3000.0 Hz |
| 4 kHz | **no** (4 < 6) | **1000 Hz** (4000 − 3000) | ✓ 1000.0 Hz |
| 2 kHz | **no** | |3000 − 2·2000| = **1000 Hz = fs/2**, justo en el borde | ✓ último bin (999 Hz) |

### 2. Fs fija y subir la frecuencia del tono

Deja **fs = 8 kHz** y sube el generador de 1000 a 7000 Hz:
* hasta 4000 Hz (fs/2) el pico avanza hacia la derecha;
* **en 4000 Hz exactos** (fs = 2f, «justo en el ancho de banda») el tono **desaparece o se debilita**;
* **por encima de 4000 Hz el pico se regresa**: 5000 Hz aparece en 3000 Hz, 6000 en 2000 y 7000 en 1000.

Es el efecto «espejo» respecto de fs/2.

### 3. Barrido (chirp): la demostración más visual

WAV `NYQUIST_barrido_100Hz_20kHz_fs48k.wav` (de 100 Hz a 20 kHz en 20 s). Con cualquier fs, el pico sube hasta fs/2, rebota, baja hasta 0, vuelve a subir… en **zigzag**. Cada rebote es un múltiplo de fs/2. Con fs = 32 kHz solo rebota una vez; con fs = 2 kHz rebota muchas veces.

### 4. Onda cuadrada: una señal que NO tiene ancho de banda finito

Cuadrada de 500 Hz: tiene armónicos impares en 1.5, 2.5, 3.5… kHz **sin fin**. Por más alta que sea fs, siempre hay armónicos por encima de fs/2 que se doblan y se mezclan con los reales. Compara fs = 32 kHz (pocos alias, débiles) contra fs = 4 kHz (muchos picos que no son múltiplos de 500 Hz). **Lección:** para cumplir Nyquist hay que **limitar la banda antes de muestrear**, y para eso existe el filtro antialiasing.

### 5. Voz o música con el micrófono: el filtro antialiasing en acción

El Sallen-Key corta en ~2.3 kHz, así que la señal del micrófono tiene B ≈ 2.3–3 kHz:
* **fs = 8 o 16 kHz:** fs > 2B, el espectro y la detección de notas funcionan bien.
* **fs = 4 kHz:** fs ≈ 2B, en el límite: lo que pasa de 2 kHz empieza a doblarse.
* **fs = 2 kHz:** fs < 2B: los armónicos de 1 a 2.3 kHz se doblan; aparecen picos falsos y el detector de notas se equivoca.

**Lección:** el filtro antialiasing debe tener su corte **por debajo de fs/2**. Con fs = 16 kHz (fs/2 = 8 kHz) el filtro de 2.3 kHz sobra; con fs = 4 kHz ya no alcanza.

## Para explicarlo (cálculo de la frecuencia aparente)

  f_aparente = | f − m·fs |,  con m = el entero más cercano a f/fs

Ejemplos: fs = 8 kHz y f = 5 kHz → m = 1 → |5000 − 8000| = 3000 Hz. fs = 2 kHz y f = 3 kHz → m = 2 → |3000 − 4000| = 1000 Hz.

Por qué ocurre: las muestras de sin(2π f n/fs) y de sin(2π (f − m·fs) n/fs) son **idénticas** para todo n, porque difieren en 2π·m·n, un número entero de vueltas. Después de muestrear no hay forma de saber cuál de las dos era.
