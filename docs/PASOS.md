# Paso a paso: dónde está cada requisito en el código y qué hace

Este documento recorre la práctica en el orden del PDF. Para cada paso muestra **el código**, **dónde está** (archivo y líneas, con enlace) y **qué hace cada parte**.

> Si cambias el código, los números de línea pueden moverse unas cuantas posiciones: busca el nombre de la función o el comentario `Paso N`.

**Mapa rápido**

| Parte de la práctica | Archivo |
|---|---|
| Actividad 1 a) adquisición, c) transmisión, tareas y colas | [src/main.cpp](../src/main.cpp) |
| Actividad 1 b) Pasos 1 a 7 (DC, Hann, FFT, magnitud, dBFS, saturación, 8 bits) | [src/dsp.h](../src/dsp.h) |
| Actividad 2, a) a e) (versión mínima) | [pc/actividad2_receptor/receptor_basico.py](../pc/actividad2_receptor/receptor_basico.py) |
| Actividad 2 dentro de la GUI completa | [pc/actividad2_receptor/protocolo.py](../pc/actividad2_receptor/protocolo.py) + [pc/analizador.py](../pc/analizador.py) |
| Extra B (notas) | [pc/extra_b_notas/detector_notas.py](../pc/extra_b_notas/detector_notas.py) |
| Extras sin puntos (diagnóstico, audio de prueba) | [src/extras.h](../src/extras.h), [pc/extra_a_diagnostico/](../pc/extra_a_diagnostico/), [pc/pruebas_sin_hardware/](../pc/pruebas_sin_hardware/) |

---

# ACTIVIDAD 1: firmware (ESP32)

## A. Muestreo a fs = 16 kHz constante, con `adc_continuous` y DMA (5.1 a)

**Dónde:** [src/main.cpp:75-89](../src/main.cpp#L75-L89) (configuración) y [src/main.cpp:196-240](../src/main.cpp#L196-L240) (`adc_close` y `adc_open`).

```cpp
#define ADC_DECIM        2
#define ADC_CH           ADC_CHANNEL_6                 // ADC1_CH6 = GPIO34
...
static constexpr uint32_t ADC_RAW_FS     = (uint32_t)dsp::FS * ADC_DECIM;   // 16000·2 = 32000

static bool adc_open(uint32_t raw_fs) {
    ...
    adc_continuous_new_handle(&hcfg, &adc_handle);       // 1) crear el driver
    pat.atten     = ADC_ATTEN_DB_12;                      // rango ~0-3.1 V
    pat.channel   = ADC_CH;
    pat.unit      = ADC_UNIT_1;
    pat.bit_width = ADC_BITWIDTH_12;
    dcfg.sample_freq_hz = raw_fs;                         // 32 000 Hz en el modo de la práctica
    adc_continuous_config(adc_handle, &dcfg);             // 2) configurar
    adc_continuous_start(adc_handle);                     // 3) arrancar: desde aquí convierte solo
}
```

**Qué hace:**
- `adc_continuous` pone al ADC en **modo continuo**: el hardware convierte por su cuenta, al ritmo de un reloj, y el **DMA** copia los resultados a memoria sin usar la CPU. Por eso la frecuencia de muestreo es **constante**: no depende de lo que tarde el resto del programa.
- `pat.*` configura qué se convierte: el canal 6 del ADC1 (GPIO34), con 12 bits (códigos de 0 a 4095) y atenuación de 12 dB, para aceptar de ~0.15 a ~3.1 V.
- `adc_open` sigue la secuencia que documenta ESP-IDF (crear → configurar → arrancar), y `adc_close` la inversa (detener → liberar). La tarea de adquisición abre el ADC al arrancar y, si la GUI cambia la fuente o la fs, lo cierra y lo vuelve a abrir desde cero.
- **¿Por qué `ADC_RAW_FS` = 32 000 y no 16 000?** En el ESP32 clásico el driver `adc_continuous` no acepta menos de 20 kHz (`SOC_ADC_SAMPLE_FREQ_THRES_LOW`). Por eso se muestrea a 32 kHz y se **promedian pares** de muestras ([main.cpp:337-348](../src/main.cpp#L337-L348)): el resultado son 16 000 muestras por segundo, exactas y constantes. Es una adaptación obligada por el hardware y conviene mencionarla en el reporte. Efecto secundario: promediar 2 muestras es un filtro suave de respuesta |cos(π f / 32 000)| (−2.2 dB a 7 kHz). Ver [VALIDACION.md](VALIDACION.md).

```cpp
            for (uint32_t i = 0; i < nparsed; i++) {
                const adc_continuous_data_t& d = adc_parsed[i ^ I2S_PAIR_SWAP];   // orden cronológico
                if (!d.valid || d.channel != ADC_CH) continue;
                if (plan.average)  dec_acc += d.raw_data;          // 16 kHz: promedio de pares
                else if (!dec_cnt) dec_acc  = d.raw_data;          // otras fs (EXTRA): 1 de cada D
                if (++dec_cnt >= plan.decim) {
                    push((uint16_t)(plan.average ? (dec_acc + plan.decim / 2) / plan.decim : dec_acc));
                    dec_acc = dec_cnt = 0;
                }
            }
```
- `adc_continuous_read()` entrega un bloque de conversiones y `adc_continuous_parse_data()` las decodifica en (canal, valor).
- **`i ^ I2S_PAIR_SWAP` (orden de las muestras):** en el ESP32 clásico el ADC continuo pasa por el periférico I2S, que guarda 2 muestras por palabra de 32 bits con la más reciente primero. El DMA entrega el orden n+1, n, n+3, n+2… y el driver no lo corrige ([main.cpp:242-252](../src/main.cpp#L242-L252)). `i ^ 1` intercambia cada par (0↔1, 2↔3), así que las muestras se recorren en orden cronológico.
  - **Cómo se descubrió:** al tomar 1 de cada 3 muestras (fs = 7 kHz) aparecía un pico falso en **fs/2 − f**. Un error de tiempo que alterna adelante y atrás equivale a multiplicar la señal por (−1)ⁿ, y eso desplaza el espectro fs/2. Con la corrección, ese pico bajó de −27 dB a −65 dB, al nivel del ruido.
  - A 16 kHz no afecta: se promedian los dos elementos del par y el orden no importa.
- `dec_acc` suma 2 muestras; al completar el par, `push()` recibe su promedio redondeado (`+ decim/2` antes de dividir): esa es la muestra de 16 kHz.

## B. Tramas de 2048 muestras con 800 nuevas cada vez (traslape de 1248)

**Dónde:** [src/main.cpp:284-306](../src/main.cpp#L284-L306), función `push` dentro de `task_acquisition`.

```cpp
    auto push = [&](uint16_t s) {
        ring[w] = s;
        w = (w + 1) & (dsp::N - 1);
        if (filled < dsp::N) filled++;
        since++;
        if (filled < dsp::N || since < plan.hop) return;   // plan.hop = 800 a 16 kHz
        since = 0;
        if (!g_streaming) return;
        const uint16_t this_seq = seq++;         // el id avanza aunque la trama se pierda
        uint8_t idx;
        if (xQueueReceive(q_raw_free, &idx, 0) != pdTRUE) { g_drop_acq = g_drop_acq + 1; return; }
        const size_t first = dsp::N - w;
        memcpy(raw_pool[idx].s, &ring[w], first * sizeof(uint16_t));
        memcpy(raw_pool[idx].s + first, ring, w * sizeof(uint16_t));
        RawMsg m{idx, this_seq};
        xQueueSend(q_raw, &m, 0);
    };
```

**Qué hace, línea por línea:**
1. `ring[w] = s`: guarda la muestra en un **anillo** (buffer circular) de 2048 posiciones.
2. `w = (w + 1) & (N - 1)`: avanza el índice y, al llegar a 2048, regresa a 0. Como N es potencia de 2, `& 2047` equivale a `% 2048`, pero es más rápido.
3. `filled` cuenta cuántas muestras válidas hay (al arrancar hay que juntar 2048 antes de la primera trama). `since` cuenta cuántas llegaron desde la última trama.
4. `if (... since < plan.hop) return;`: solo cada **800** muestras nuevas (`plan.hop`, que vale fs/20 = 800 a 16 kHz) se emite una trama. Con 16 000 muestras/s salen **16000 / 800 = 20 tramas/s**, como pide la Tabla 1. Cada trama tiene las últimas 2048 muestras, así que comparte **2048 − 800 = 1248** con la anterior: ese es el traslape.
5. `this_seq = seq++`: el número de trama que irá en la cabecera. Avanza **aunque la trama se descarte**, para que la PC vea el salto y cuente la pérdida.
6. `xQueueReceive(q_raw_free, &idx, 0)`: pide un buffer libre del **pool** (ver C). Si no hay ninguno, el procesamiento va atrasado: la trama se descarta y se cuenta en `g_drop_acq`.
7. Los dos `memcpy` copian el anillo **en orden cronológico**: la muestra más antigua está en `ring[w]`, así que primero se copia de `w` al final y luego de 0 a `w`.
8. `xQueueSend(q_raw, &m, 0)`: manda a la tarea de procesamiento el **índice** del buffer y el número de trama.

## C. Tres tareas, cada una en su núcleo, comunicadas con colas (5.1)

**Dónde:** [src/main.cpp:520-547](../src/main.cpp#L520-L547) (`setup`).

```cpp
    q_raw      = xQueueCreate(RAW_POOL, sizeof(RawMsg));
    q_raw_free = xQueueCreate(RAW_POOL, sizeof(uint8_t));
    q_tx       = xQueueCreate(TX_POOL, sizeof(uint8_t));
    q_tx_free  = xQueueCreate(TX_POOL, sizeof(uint8_t));
    ...
    for (uint8_t i = 0; i < RAW_POOL; i++) xQueueSend(q_raw_free, &i, 0);
    for (uint8_t i = 0; i < TX_POOL; i++)  xQueueSend(q_tx_free, &i, 0);
    ...
    xTaskCreatePinnedToCore(task_serial,      "serial", 4096, nullptr, 3, nullptr, 0);
    xTaskCreatePinnedToCore(task_acquisition, "acq",    4096, nullptr, 5, nullptr, 0);
    xTaskCreatePinnedToCore(task_processing,  "proc",   6144, nullptr, 4, nullptr, core_proc);
```

**Qué hace:**
- **Pool de buffers con colas.** Hay 4 buffers de muestras crudas (`raw_pool`) y 4 de paquetes (`tx_pool`). Cada par de colas funciona así:
  - `q_raw_free` contiene los **índices de los buffers libres** (al inicio: 0, 1, 2, 3);
  - adquisición toma un índice, llena ese buffer y lo manda por `q_raw`;
  - procesamiento lo usa y devuelve el índice a `q_raw_free`.

  Por la cola viaja **1 byte** (el índice), no los 4 KB de la trama. `q_tx` y `q_tx_free` funcionan igual entre procesamiento y transmisión.
- **`xTaskCreatePinnedToCore(..., núcleo)`** crea cada tarea fijada a un núcleo:

| Tarea | Núcleo | Prioridad | Por qué |
|---|---|---|---|
| adquisición | 0 | 5 (la más alta) | El ADC no puede esperar: si no se leen sus datos, se pierden muestras |
| transmisión | 0 | 3 | Comparte núcleo con adquisición: las dos hacen E/S y casi siempre están esperando |
| procesamiento | 1 | 4 | La FFT (~5 ms) corre sola en su núcleo y nunca retrasa al ADC ni al puerto serie |

---

## Paso 1: eliminación de la componente de DC (Ec. 1)

**Dónde:** [src/dsp.h:67-70](../src/dsp.h#L67-L70), dentro de `SpectrumEngine::process()`.

```cpp
        // Paso 1, Ec. (1): restar la media de la trama (elimina DC)
        uint32_t sum = 0;                         // 2048*4095 < 2^24: exacto en float
        for (int n = 0; n < N; n++) sum += x[n];
        const float mean = (float)sum / (float)N;
```
y la resta, que se hace junto con el Paso 2 en la línea 74: `((float)x[n] - mean)`.

**Qué hace:**
- `x[n]` son los 2048 códigos del ADC (0 a 4095). La señal está montada sobre ~1.65 V (unas 2048 cuentas).
- El lazo suma las 2048 muestras en un **entero** de 32 bits: la suma máxima, 2048 × 4095 ≈ 8.4 millones, cabe sin error.
- `mean` = suma / N es la media: la Ec. (1) del PDF, x̃[n] = x[n] − (1/N) Σ x[m].
- **Por qué importa:** sin restarla, el bin k = 0 tendría un valor enorme y su fuga contaminaría los primeros bins. Después de este paso **el bin 0 ya no tiene significado físico** (advertencia del PDF): por eso la GUI y el receptor buscan el pico desde k = 1.

## Paso 2: ventana de Hann (Ec. 2)

**Dónde:** la ventana se calcula una sola vez en [src/dsp.h:44-45](../src/dsp.h#L44-L45) (`init`) y se aplica en [src/dsp.h:73-76](../src/dsp.h#L73-L76) (`process`).

```cpp
        for (int n = 0; n < N; n++)
            win_[n] = (float)(0.5 * (1.0 - cos(K_2PI * n / (N - 1))));
...
        for (int n = 0; n < N; n++) {
            re_[n] = ((float)x[n] - mean) * win_[n];
            im_[n] = 0.0f;
        }
```

**Qué hace:**
- `win_[n]` = ½[1 − cos(2πn/(N−1))]: la Ec. (2) **tal cual** (con N − 1 en el denominador). Vale 0 en los extremos y 1 en el centro.
- Se calcula en `init()`, una sola vez y en `double`, y se guarda. En cada trama solo se multiplica, lo que ahorra 2048 cosenos cada 50 ms.
- `re_[n] = (x[n] − media) · w[n]` hace en una sola línea el Paso 1 (resta) y el Paso 2 (ventana).
- `im_[n] = 0` porque la señal de entrada es real. La FFT trabaja con números complejos: `re_` es la parte real e `im_` la imaginaria.
- **Por qué importa:** la FFT supone que la trama se repite periódicamente. Si el tono no completa ciclos enteros, la unión produce un salto que «fuga» energía a todos los bins. La ventana lleva los extremos suavemente a 0 y elimina ese salto. A cambio, la amplitud del pico baja a la mitad (ganancia coherente ≈ 0.5), y el Paso 5 lo compensa.

## Paso 3: FFT de N = 2048 puntos (Ec. 3)

**Dónde:** se llama en [src/dsp.h:80](../src/dsp.h#L80) y está implementada en [src/dsp.h:123-145](../src/dsp.h#L123-L145).

```cpp
    void fft() {
        for (int i = 0; i < N; i++) {                 // reordenar por bit-reversal
            const int j = rev_[i];
            if (j > i) { /* intercambiar re_[i]<->re_[j] e im_[i]<->im_[j] */ }
        }
        for (int len = 2; len <= N; len <<= 1) {      // etapas de mariposas
            const int half = len >> 1;
            const int step = N / len;
            for (int i = 0; i < N; i += len) {
                for (int j = 0, k = 0; j < half; j++, k += step) {
                    const float wr = cos_[k], wi = -sin_[k];   // W = e^{-j2πk/N}
                    const int a = i + j, b = a + half;
                    const float tr = re_[b] * wr - im_[b] * wi;  // (tr, ti) = W·X[b]
                    const float ti = re_[b] * wi + im_[b] * wr;
                    re_[b] = re_[a] - tr;  im_[b] = im_[a] - ti; // X[b] = X[a] − W·X[b]
                    re_[a] += tr;          im_[a] += ti;         // X[a] = X[a] + W·X[b]
                }
            }
        }
    }
```

**Qué hace:**
- Es una FFT **radix-2 de decimación en el tiempo** (Cooley-Tukey), programada a mano y sin bibliotecas: calcula **exactamente la misma DFT de la Ec. (3)**, pero rápido.
- **Idea:** una DFT de 2048 puntos se puede escribir como dos DFT de 1024 (muestras pares e impares), cada una como dos de 512, y así hasta DFT de 2 puntos. Son log₂(2048) = **11 etapas**.
- **Bit-reversal:** para hacerlo sobre el mismo arreglo («in-place»), la entrada se reordena invirtiendo los 11 bits de cada índice. La tabla `rev_` se precalcula en `init()`.
- **Mariposa** (las 4 líneas del lazo interior): combina dos valores con un **factor de giro** W = e^(−j2πk/N), precalculado en `cos_`/`sin_`. `(tr, ti)` es el producto complejo W·X[b].
- **Costo:** N/2 · log₂N ≈ 11 000 multiplicaciones complejas, contra N² ≈ 4.2 millones de la DFT directa. Por eso tarda unos **5 ms** en el ESP32.
- **Verificación:** este mismo `dsp.h` se compila en la PC y su salida se compara contra `numpy.fft`: la diferencia es **0 cuentas** (`tests/test_pipeline.py`, sección 2).
- Cada X[k] corresponde a la frecuencia f_k = k · fs/N = **k · 7.8125 Hz** (Ec. 4).

## Paso 4: magnitud (Ec. 5)

**Dónde:** [src/dsp.h:86-87](../src/dsp.h#L86-L87).

```cpp
        for (int k = 0; k < N_BINS; k++) {
            const float mag = sqrtf(re_[k] * re_[k] + im_[k] * im_[k]);   // Ec. (5)
```

**Qué hace:**
- `|X[k]| = √(Re² + Im²)`. La fase se descarta, porque el analizador solo muestra cuánta energía hay en cada frecuencia.
- El lazo va **solo hasta N_BINS = 1024**: como la señal es real, X[N−k] = X*[k] y la segunda mitad es un espejo de la primera. Los bins 0 a 1023 cubren de 0 a 7992.19 Hz.

## Paso 5: normalización y conversión a dBFS (Ecs. 6 y 7)

**Dónde:** la referencia está en [src/dsp.h:26-31](../src/dsp.h#L26-L31) y la conversión en [src/dsp.h:88](../src/dsp.h#L88).

```cpp
constexpr float A_FS   = 2048.0f;
constexpr float X_REF  = A_FS * N / 4.0f;        // = 2^20 = 1 048 576
constexpr float EPS    = 1e-12f;
...
            float db = 20.0f * log10f(mag / X_REF + EPS);                 // Ec. (7)
```

**Qué hace:**
- **X_REF** es la magnitud que produce el seno **más grande que cabe en el ADC** (amplitud 2048 cuentas) cuando cae justo en un bin:
  - la FFT de un seno de amplitud A da A·N/2 en su bin, porque la energía se reparte entre +f y −f;
  - la ventana de Hann multiplica por 0.5.

  Entonces X_REF = 2048 · 2048/2 · 0.5 = 2048·2048/4 = **2²⁰**.
- `20·log10(mag / X_REF)` expresa cada bin en **dBFS**: 0 dB es el seno de plena escala, −6.02 dB la mitad de amplitud, −20 dB una décima.
- `EPS = 10⁻¹²` evita log10(0) = −∞ cuando un bin vale cero; su efecto (−240 dB) queda muy por debajo del rango útil.

## Paso 6: saturación al rango [−120, 0] dB (Ec. 8)

**Dónde:** [src/dsp.h:89-90](../src/dsp.h#L89-L90).

```cpp
            if (db < D_MIN) db = D_MIN;                                   // Ec. (8)
            if (db > D_MAX) db = D_MAX;
```

**Qué hace:** recorta a [−120, 0] dB. Abajo no se pierde nada útil, porque el ruido del ADC está en unos −74 dB o más. Arriba solo una señal mayor que la plena escala pasaría de 0 dB, y el propio ADC ya la recortaría.

## Paso 7: cuantificación a 8 bits (Ec. 9)

**Dónde:** [src/dsp.h:85](../src/dsp.h#L85) y [src/dsp.h:93-94](../src/dsp.h#L93-L94).

```cpp
        constexpr float SCALE = 255.0f / (D_MAX - D_MIN);          // 255/120
...
            const float v = (db - D_MIN) * SCALE;
            q[k] = (uint8_t)floorf(v + QUANT_GUARD);
```

**Qué hace:**
- `(db − (−120)) · 255/120` transforma [−120, 0] dB en [0, 255]: −120 dB da 0 y 0 dB da 255.
- `floorf` **trunca**, como pide el PDF (⌊·⌋). Cada escalón vale 120/255 = **0.47 dB**, y el error de cuantificación queda en [0, 0.47) dB.
- `QUANT_GUARD = 0.001` ([dsp.h:102](../src/dsp.h#L102)) es una guarda numérica, y la declaro con transparencia. En `float`, un valor que en teoría es exactamente −40.000 dB puede calcularse como 169.99999 y caer al escalón 169 en lugar de 170. Sumar 0.001 de escalón (0.0005 dB) evita ese error de redondeo sin cambiar el resultado de forma apreciable.
- El resultado, `q[0..1023]`, son los 1024 bytes que viajan a la PC.

## Tabla 3: armar la trama

**Dónde:** [src/main.cpp:391-399](../src/main.cpp#L391-L399), en `task_processing`.

```cpp
        const int64_t t0 = esp_timer_get_time();
        engine.process(raw_pool[m.idx].s, pkt + 6);          // Pasos 1-7 escriben q[] en pkt[6..1029]
        const uint32_t dt = (uint32_t)(esp_timer_get_time() - t0);

        pkt[0] = SYNC0; pkt[1] = SYNC_SPEC;                    // 0xAA 0x55
        pkt[2] = m.seq & 0xFF; pkt[3] = m.seq >> 8;            // número de trama (little-endian)
        pkt[4] = dsp::N_BINS & 0xFF; pkt[5] = dsp::N_BINS >> 8; // N_BINS = 1024 (little-endian)
```

**Qué hace:**
- `engine.process(..., pkt + 6)` escribe los 1024 bytes q[k] **directamente después de la cabecera**, sin copiar nada.
- **Little-endian:** un número de 16 bits se envía con el byte **bajo** primero (`& 0xFF`) y el **alto** después (`>> 8`). Por ejemplo, 1024 = 0x0400 se envía como `00 04`.
- La trama completa mide 6 + 1024 = **1030 bytes**, como en la Tabla 3.

## Transmisión: la única tarea que usa el puerto serie (5.1 c)

**Dónde:** [src/main.cpp:503-506](../src/main.cpp#L503-L506), en `task_serial`.

```cpp
        if (xQueueReceive(q_tx, &t, pdMS_TO_TICKS(2)) == pdTRUE) {
            if (g_streaming) { Serial.write(tx_pool[t], FRAME_BYTES); g_frames_sent = g_frames_sent + 1; }
            xQueueSend(q_tx_free, &t, 0);
        }
```

**Qué hace:**
- Espera hasta 2 ms una trama lista en `q_tx`, la envía completa con `Serial.write` y devuelve el buffer al pool (`q_tx_free`).
- `Serial` aparece **solo en esta tarea**. Si dos tareas escribieran al puerto, sus bytes podrían intercalarse y romper las tramas.
- `g_streaming` vale `true` desde el arranque ([main.cpp:164](../src/main.cpp#L164)): el ESP32 envía tramas de la Tabla 3 **sin que la PC tenga que pedirlas**. Cualquier receptor que solo abra el puerto, como el de la Actividad 2, las recibe.

## V5: medición del tiempo de procesamiento

**Dónde:** [src/main.cpp:391-393](../src/main.cpp#L391-L393) y [src/main.cpp:412-415](../src/main.cpp#L412-L415).

```cpp
        const int64_t t0 = esp_timer_get_time();
        engine.process(raw_pool[m.idx].s, pkt + 6);
        const uint32_t dt = (uint32_t)(esp_timer_get_time() - t0);
...
        sum_us += dt; count++;
        if (dt > max_us) max_us = dt;
        g_proc_mean_us = (uint32_t)(sum_us / count);
        g_proc_max_us  = max_us;
```

**Qué hace:** `esp_timer_get_time()` da el tiempo en microsegundos. La diferencia antes y después de `process()` es lo que tardan los Pasos 1 a 7. Se acumulan la **media** y el **máximo**. La GUI los recibe cada segundo, solo si los pide, y la prueba V5 los guarda. Medido en la placa: **4.9 ms de media y 5.1 ms de máximo**, de los 50 ms disponibles por trama.

---

# ACTIVIDAD 2: receptor en la PC

La versión mínima, con solo lo que pide la actividad, está en [pc/actividad2_receptor/receptor_basico.py](../pc/actividad2_receptor/receptor_basico.py). Se ejecuta con `py receptor_basico.py COM6`. La GUI completa ([pc/analizador.py](../pc/analizador.py)) hace lo mismo con `protocolo.py` y además los extras.

## a) Abrir el puerto y sincronizar con 0xAA 0x55

**Dónde:** [receptor_basico.py:88](../pc/actividad2_receptor/receptor_basico.py#L88) y [receptor_basico.py:48-57](../pc/actividad2_receptor/receptor_basico.py#L48-L57).

```python
    ser = serial.Serial(puerto, 921600, timeout=0)
...
            i = self.buf.find(b"\xAA\x55")
            if i < 0:
                del self.buf[:-1]          # conservar el último byte por si es un 0xAA
                break
            del self.buf[:i]
            if len(self.buf) < HEADER:
                break
```

**Qué hace:**
- Abre el puerto a 921 600 bps. `timeout=0` hace que `read()` nunca bloquee la ventana.
- El puerto entrega un **chorro de bytes sin separadores**: si abres el puerto a mitad de una trama, lo primero que llega es el final de esa trama. `find(b"\xAA\x55")` busca el inicio de la siguiente, y `del self.buf[:i]` tira la basura anterior.
- Si no encuentra la sincronía, conserva el último byte (podría ser el `0xAA` de una sincronía partida entre dos lecturas).

## b) Validar N_BINS y detectar tramas perdidas

**Dónde:** [receptor_basico.py:59-76](../pc/actividad2_receptor/receptor_basico.py#L59-L76).

```python
            contador, n_bins = struct.unpack_from("<HH", self.buf, 2)
            if n_bins != N_BINS:
                del self.buf[:1]
                continue
            ...
            if self.ultimo is not None:
                salto = (contador - self.ultimo) & 0xFFFF
                if 1 < salto < 0x8000:
                    self.perdidas += salto - 1
            self.ultimo = contador
```

**Qué hace:**
- `struct.unpack_from("<HH", buf, 2)` lee, desde el byte 2, dos enteros de 16 bits sin signo (`H`) en little-endian (`<`): el contador y N_BINS.
- **Validar N_BINS:** los datos q[k] pueden contener por casualidad los bytes `AA 55`. Si después no viene `00 04` (1024), era una **falsa sincronía**: se salta un byte y se busca de nuevo.
- **Pérdidas:** si llega la trama 41 después de la 38, se perdieron 41 − 38 − 1 = **2**.
  - `& 0xFFFF` hace la resta módulo 65 536, para que funcione cuando el contador pasa de 65 535 a 0.
  - Un salto «hacia atrás» (≥ 0x8000) se interpreta como reinicio del ESP32, no como 60 000 pérdidas.

## c) Bytes a dB con la transformación inversa (Paso 8, Ec. 11)

**Dónde:** [receptor_basico.py:81-83](../pc/actividad2_receptor/receptor_basico.py#L81-L83).

```python
def bytes_a_db(q):
    return D_MIN + q.astype(np.float64) * (D_MAX - D_MIN) / 255.0      # −120 + q·120/255
```

**Qué hace:** deshace el Paso 7, con X_dB = −120 + q · 120/255. Por ejemplo, q = 229 da −12.24 dB (Tabla 2).
- `D_MIN` y `D_MAX` deben ser **idénticos** a los del firmware (`dsp.h`). Si no, el espectro se vería desplazado o comprimido.
- El PDF dice «transformación inversa de la ecuación (1)», pero es una errata: la inversa es la **Ec. (11)**, que deshace la (9).

## d) Graficar en tiempo real: X en Hz, Y fijo en [−120, 0] dB

**Dónde:** [receptor_basico.py:90-111](../pc/actividad2_receptor/receptor_basico.py#L90-L111).

```python
    f = np.arange(N_BINS) * DF                              # f_k = k·7.8125 Hz (Ec. 4)
    win.setYRange(D_MIN, D_MAX, padding=0)                  # eje vertical FIJO
    ...
    timer.start(10)                                          # revisar el puerto cada 10 ms
    ...
        curva.setData(f, db)                                 # redibujar
```

**Qué hace:**
- El eje X se construye con la Ec. (4): cada bin k está en k·fs/N Hz.
- `setYRange(-120, 0)` fija el eje vertical, como pide el PDF, para que la escala no salte con cada trama.
- Un temporizador revisa el puerto cada 10 ms y redibuja la trama más reciente. Llegan 20 por segundo.

## e) Frecuencia del pico máximo

**Dónde:** [receptor_basico.py:112-115](../pc/actividad2_receptor/receptor_basico.py#L112-L115).

```python
        k = int(np.argmax(db[1:])) + 1
        texto.setText(f"Pico máximo: {k * DF:.1f} Hz (bin k = {k}, {db[k]:.1f} dBFS) ...")
```

**Qué hace:** busca el bin con más dB y lo convierte a Hz con k·Δf. Empieza en `db[1:]` y suma 1 porque **el bin 0 no tiene significado físico** después de quitar la DC (advertencia del PDF). La GUI completa además refina la frecuencia del pico con interpolación parabólica.

---

# EXTRA B: detección de notas

Ver el algoritmo completo y comentado en [pc/extra_b_notas/detector_notas.py](../pc/extra_b_notas/detector_notas.py) y la justificación en [EXTRA_B_NOTAS.md](EXTRA_B_NOTAS.md). En resumen:

1. picos que sobresalen al menos 18 dB del ruido;
2. interpolación parabólica para tener precisión mejor que Δf;
3. candidatas a fundamental (pico/1..4) con puntuación «lo que explica − lo que no explica»;
4. conversión a nota con `69 + 12·log2(f/440)`;
5. voto de 4 de las últimas 7 tramas.
