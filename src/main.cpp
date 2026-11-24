/**
 * Práctica 2 - Analizador de espectro en tiempo real (ESP32)
 *
 * Arquitectura: TRES tareas de FreeRTOS que se comunican SOLO mediante colas
 * (y un stream buffer para el audio inyectado desde la PC):
 *
 *   ┌────────────────┐  q_raw   ┌────────────────┐  q_tx    ┌────────────────┐
 *   │ ADQUISICIÓN    │ ───────► │ PROCESAMIENTO  │ ───────► │ TRANSMISIÓN    │
 *   │ (núcleo 0)     │ ◄─────── │ (núcleo 1)     │ ◄─────── │ (núcleo 0)     │
 *   │ ADC continuo   │ q_raw_   │ DC, Hann, FFT, │ q_tx_    │ ÚNICA tarea que│
 *   │ + DMA, o audio │  free    │ dBFS, 8 bits   │  free    │ usa el Serial  │
 *   │ inyectado      │          │                │          │ (TX y RX)      │
 *   └────────────────┘          └────────────────┘          └────────────────┘
 *
 * Las colas "free" forman un pool de buffers: ninguna trama de 4 KB se copia por
 * la cola, solo viaja el índice del buffer.
 *
 * FUENTES DE MUESTRAS (misma cadena de procesamiento para ambas):
 *   SRC_ADC : micrófono electret -> ADC1 (adc_continuous, DMA)
 *   SRC_PC  : la PC envía muestras de 12 bits por el puerto serie (audio de
 *             prueba). Sirve para validar el firmware sin micrófono.
 *
 * Protocolo ESP32 -> PC (Tabla 3 del PDF):
 *   [0xAA 0x55][frame_id u16][N_BINS u16 = 1024][q[0..1023]]          (1030 B)
 *   Extensión (cada 1 s, para la validación V5; solo si la GUI envió algún comando):
 *   [0xAA 0x56][9 x u32 little-endian][checksum = suma de los 36 B]    (39 B)
 *   Extensión (diagnóstico, solo si la PC lo pide con CMD_SCOPE): osciloscopio
 *   [0xAA 0x57][seq u16][n u16 = 1024][cal_mV[5] u16][x[0..n-1] u16][checksum]  (2065 B)
 *     x = códigos crudos del ADC (las 1024 muestras más recientes de la trama);
 *     cal_mV = voltaje calibrado de los códigos 0, 1024, 2048, 3072, 4095
 *     (la PC interpola para convertir cualquier código a voltios).
 * Protocolo PC -> ESP32 (comandos):
 *   [0xA5 0x5A][cmd][len u16][payload][checksum = (cmd+len_lo+len_hi+sum(payload)) & 0xFF]
 *
 * ─────────────────────────────────────────────────────────────────────────────
 * MAPA DE REQUISITOS DEL PDF -> DÓNDE SE CUMPLEN
 * ─────────────────────────────────────────────────────────────────────────────
 *  Tabla 1  fs = 16 kHz ............... ADC_RAW_FS / ADC_DECIM + adc_open()
 *  Tabla 1  N = 2048, Hann ............ dsp.h (dsp::N, SpectrumEngine::init)
 *  Tabla 1  20 espectros/s (HOP 800) .. task_acquisition() -> push()
 *  Tabla 1  dBFS, 8 bits .............. dsp.h process() (Ecs. 1-9)
 *  Tabla 1  921 600 bps ............... SERIAL_BAUD
 *  Tabla 3  trama AA 55|seq|N_BINS|q .. task_processing() (cabecera) + task_serial() (envío)
 *  5.1 a)   adc_continuous + DMA ...... adc_open(), task_acquisition()
 *  5.1 b)   DC, Hann, FFT, dBFS, 8 b .. task_processing() -> engine.process()
 *  5.1 c)   única tarea con Serial .... task_serial()
 *  5.1      tareas en sus núcleos ..... setup(): xTaskCreatePinnedToCore (núcleos 0 y 1)
 *  5.1      comunicación con colas .... q_raw/q_raw_free, q_tx/q_tx_free (pool de buffers)
 *  V5       tiempo por trama, pérdidas  task_processing() (esp_timer) + send_stats()
 *
 *  EXTRAS (NO los pide la práctica; marcados con "EXTRA" en el código):
 *   - Fuente SRC_PC: la GUI envía audio de prueba por el puerto y el ESP32 lo procesa con la
 *     misma cadena (para probar sin generador). El ADC no interviene en ese modo.
 *   - Estadísticas 0xAA 0x56 y osciloscopio 0xAA 0x57 (extras.h): solo si la GUI los pide.
 *   - fs variable para demostrar el criterio de Nyquist (CMD_SET_FS, plan_for()).
 *   - Sin ningún comando de la PC, el ESP32 envía SOLO tramas de la Tabla 3 desde el arranque.
 */

#include <Arduino.h>
#include "esp_adc/adc_continuous.h"
#include "soc/soc_caps.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "freertos/stream_buffer.h"
#include "dsp.h"      // cadena obligatoria: Pasos 1-7 del PDF
#include "extras.h"   // EXTRA (no requerido): voltímetro/osciloscopio de diagnóstico

// ============================================================================
// Configuración dependiente de la placa
// ============================================================================
#define SERIAL_BAUD 921600

#if CONFIG_IDF_TARGET_ESP32
// ESP32 clásico: adc_continuous exige fs >= 20 kHz (SOC_ADC_SAMPLE_FREQ_THRES_LOW).
// Para obtener 16 kHz efectivos se muestrea a 32 kHz y se promedian pares (decimación 2).
// Se probó sobremuestrear a 128 y 256 kHz (promedio de 8 y 16): el piso de ruido bajó ~9 dB
// pero el ADC del ESP32 pierde ganancia a esas velocidades (la señal bajó ~6 dB y el DC se
// desplazó), así que la SNR real solo mejoró ~2 dB y se perdía exactitud en dBFS.
#define ADC_DECIM        2
#define ADC_CH           ADC_CHANNEL_6                 // ADC1_CH6 = GPIO34
#else
// ESP32-S3 y similares: se puede muestrear directamente a 16 kHz.
#define ADC_DECIM        1
#define ADC_CH           ADC_CHANNEL_3                 // ADC1_CH3 = GPIO4 (S3)
#endif

static constexpr uint32_t ADC_RAW_FS     = (uint32_t)dsp::FS * ADC_DECIM;
static_assert(ADC_RAW_FS >= SOC_ADC_SAMPLE_FREQ_THRES_LOW, "fs del ADC por debajo del mínimo del driver");
static constexpr uint32_t ADC_CONVS      = 256;                                  // conversiones por lectura
static constexpr size_t   ADC_READ_BYTES = ADC_CONVS * SOC_ADC_DIGI_DATA_BYTES_PER_CONV;

// ----------------------------------------------------------------------------
// EXTRA (demostración del criterio de Nyquist, NO lo pide la práctica):
// la GUI puede cambiar fs en tiempo de ejecución. Al arrancar, fs = 16 kHz (Tabla 1)
// y todo funciona exactamente como pide la práctica.
//   - fs = 16 kHz: 32 kHz con promedio de pares (modo de la práctica, igual que siempre).
//   - Otras fs: se muestrea a D·fs (lo mínimo que acepta el driver) y se toma 1 de cada D
//     muestras SIN promediar. Así el muestreo es "puro": el aliasing se ve tal cual, sin el
//     filtro suave que introduciría el promedio.
//   - El salto entre tramas es fs/20, para seguir enviando 20 espectros por segundo.
//   - La trama de la Tabla 3 no cambia; la PC debe saber qué fs eligió (Δf = fs/2048).
// ----------------------------------------------------------------------------
// Rango permitido. Límite inferior: ventanas de 2048 muestras de hasta ~2 s. Límite superior:
// el salto fs/20 no debe pasar de N = 2048 muestras (si no, se saltarían muestras).
static constexpr uint32_t FS_MIN = 1000, FS_MAX = 40000;

struct AdcPlan {
    uint32_t raw_fs;    // frecuencia a la que convierte el ADC
    uint32_t decim;     // muestras del ADC por cada muestra a fs
    bool     average;   // true: promediar las D muestras; false: tomar solo la primera
    uint32_t hop;       // muestras nuevas por trama (fs/20 -> 20 espectros/s)
};

static AdcPlan plan_for(uint32_t fs) {
    AdcPlan p;
    if (fs == (uint32_t)dsp::FS) { p.decim = ADC_DECIM; p.average = true; }   // modo de la práctica
    else {
        p.decim = (SOC_ADC_SAMPLE_FREQ_THRES_LOW + fs - 1) / fs;               // ceil(mínimo / fs)
        if (p.decim < 1) p.decim = 1;
        p.average = false;
    }
    p.raw_fs = fs * p.decim;
    p.hop    = fs / 20;
    return p;
}

// ============================================================================
// Protocolo
// ============================================================================
static constexpr uint8_t  SYNC0 = 0xAA, SYNC_SPEC = 0x55, SYNC_STATS = 0x56, SYNC_SCOPE = 0x57;
static constexpr uint8_t  CMD_SYNC0 = 0xA5, CMD_SYNC1 = 0x5A;
static constexpr uint8_t  CMD_START = 0x01, CMD_STOP = 0x02, CMD_RESET_STATS = 0x03;
static constexpr uint8_t  CMD_SET_SOURCE = 0x10, CMD_SCOPE = 0x11, CMD_SET_FS = 0x12, CMD_SAMPLES = 0x20;
static constexpr uint8_t  SRC_ADC = 0, SRC_PC = 1;
static constexpr size_t   FRAME_BYTES = 6 + dsp::N_BINS;      // 1030
static constexpr size_t   RX_MAX_PAYLOAD = 1100;              // la PC parte el audio en comandos de <= 1024 B

// ============================================================================
// Recursos compartidos entre tareas
// ============================================================================
static constexpr int RAW_POOL = 4;     // tramas crudas (2048 x uint16) en vuelo
static constexpr int TX_POOL  = 4;     // paquetes listos para transmitir
static constexpr int SC_POOL  = 2;     // paquetes de osciloscopio

struct RawFrame { uint16_t s[dsp::N]; };
struct RawMsg   { uint8_t idx; uint16_t seq; };

static dsp::SpectrumEngine engine;                 // tablas + buffers de la FFT (~36 KB)
static RawFrame  raw_pool[RAW_POOL];
static uint8_t   tx_pool[TX_POOL][FRAME_BYTES];
static uint8_t   sc_pool[SC_POOL][extras::SCOPE_BYTES];   // EXTRA

static QueueHandle_t        q_raw, q_raw_free, q_tx, q_tx_free, q_sc, q_sc_free;
static StreamBufferHandle_t sb_inject;             // audio inyectado PC -> adquisición
static adc_continuous_handle_t adc_handle = nullptr;   // nullptr = ADC cerrado
static bool adc_ok = true;                         // false si el ADC no pudo abrirse (se informa a la PC)
static uint16_t cal_mv[5] = {0, 775, 1550, 2325, 3100};   // código -> mV (se calibra en setup)

// Estado de control (lo escribe la tarea serie; lo leen las demás)
// g_streaming = true desde el arranque: el ESP32 transmite tramas de la Tabla 3 aunque la
// PC no mande ningún comando (un receptor que solo "abre el puerto y sincroniza" funciona).
static volatile bool     g_streaming = true;
static volatile uint8_t  g_source    = SRC_ADC;
static volatile uint32_t g_epoch     = 0;          // cambia con START / RESET_STATS
static volatile bool     g_scope     = false;      // EXTRA: la PC pidió el osciloscopio (diagnóstico)
// EXTRA: los paquetes que no son de la Tabla 3 (estadísticas 0xAA 0x56, osciloscopio 0xAA 0x57)
// solo se envían después de que la GUI mande algún comando. Sin comandos, el flujo serie
// contiene EXCLUSIVAMENTE tramas de la Tabla 3.
static volatile bool     g_extras    = false;
static volatile uint32_t g_fs_req    = dsp::FS;    // EXTRA: fs pedida por la GUI (Nyquist)
static volatile uint32_t g_fs_act    = dsp::FS;    // fs con la que se está muestreando

// Contadores de la práctica (V5). Cada contador tiene un único "dueño".
static volatile uint32_t g_drop_acq = 0;           // dueño: adquisición (sin buffer libre)
static volatile uint32_t g_drop_tx  = 0;           // dueño: procesamiento (sin paquete libre)
static volatile uint32_t g_inj_over = 0;           // dueño: serie (stream buffer lleno)
static volatile uint32_t g_adc_ovf  = 0;           // lo incrementa la ISR del ADC
static volatile uint32_t g_frames_sent = 0;        // dueño: serie
static volatile uint32_t g_proc_mean_us = 0, g_proc_max_us = 0;  // dueño: procesamiento

// ============================================================================
// ADC continuo (DMA)  —  [PDF 5.1 a]
//   En modo continuo el hardware del ESP32 convierte solo, a ritmo fijo marcado por
//   un reloj (no por el software), y el DMA copia los resultados a memoria sin usar
//   la CPU. Por eso fs es CONSTANTE: no depende de cuánto tarde el resto del programa.
//   La tarea de adquisición solo recoge bloques ya convertidos con adc_continuous_read().
// ============================================================================
static bool IRAM_ATTR on_pool_ovf(adc_continuous_handle_t, const adc_continuous_evt_data_t*, void*) {
    g_adc_ovf = g_adc_ovf + 1;          // el pool interno del driver se desbordó
    return false;
}

/** Detiene el ADC y libera el driver (si estaba abierto). */
static void adc_close() {
    if (!adc_handle) return;
    adc_continuous_stop(adc_handle);
    adc_continuous_deinit(adc_handle);
    adc_handle = nullptr;
}

/**
 * Abre el ADC en modo continuo a `raw_fs` Hz y lo deja convirtiendo.
 * Cada vez se crea un driver NUEVO (handle nuevo). Reconfigurar el mismo handle después de
 * detenerlo dejó, en pruebas con la placa, el DMA sin entregar datos en algunos cambios de fs;
 * abrirlo desde cero es la secuencia que documenta ESP-IDF (new_handle -> config -> start).
 */
static bool adc_open(uint32_t raw_fs) {
    adc_continuous_handle_cfg_t hcfg = {};
    hcfg.max_store_buf_size = 16384;                      // ~128 ms a 32 kHz (4 B por conversión)
    hcfg.conv_frame_size    = ADC_READ_BYTES;
    if (adc_continuous_new_handle(&hcfg, &adc_handle) != ESP_OK) { adc_handle = nullptr; return false; }

    // Patrón de conversión: un solo canal (GPIO34) del ADC1, 12 bits (códigos 0..4095).
    // Atenuación de 12 dB: el ADC acepta ~0.15-3.1 V, suficiente para la señal centrada en 1.65 V.
    adc_digi_pattern_config_t pat = {};
    pat.atten     = ADC_ATTEN_DB_12;
    pat.channel   = ADC_CH;
    pat.unit      = ADC_UNIT_1;
    pat.bit_width = ADC_BITWIDTH_12;

    adc_continuous_config_t dcfg = {};
    dcfg.pattern_num    = 1;
    dcfg.adc_pattern    = &pat;
    dcfg.sample_freq_hz = raw_fs;
    dcfg.conv_mode      = ADC_CONV_SINGLE_UNIT_1;         // (el formato de salida lo elige el driver)

    adc_continuous_evt_cbs_t cbs = {};
    cbs.on_pool_ovf = on_pool_ovf;

    if (adc_continuous_config(adc_handle, &dcfg) != ESP_OK ||
        adc_continuous_register_event_callbacks(adc_handle, &cbs, nullptr) != ESP_OK) {
        adc_continuous_deinit(adc_handle);                // aún no arrancó: basta liberar
        adc_handle = nullptr;
        return false;
    }
    if (adc_continuous_start(adc_handle) != ESP_OK) { adc_close(); return false; }
    return true;
}

// Orden de las muestras en el ESP32 clásico: el ADC continuo usa el periférico I2S, que guarda
// dos muestras de 16 bits por palabra de 32 bits con la más reciente primero. El DMA entrega
// n+1, n, n+3, n+2, ...  Para recorrerlas en orden se lee el índice i XOR 1 (0<->1, 2<->3...).
// Verificado en la placa: sin esta corrección, al tomar 1 de cada 3 muestras aparece un pico
// falso en fs/2 - f (el error de tiempo alterno modula la señal por (-1)^n). Con el promedio de
// pares de la Tabla 1 (16 kHz) el orden dentro del par no afecta.
#if CONFIG_IDF_TARGET_ESP32
static constexpr uint32_t I2S_PAIR_SWAP = 1;
#else
static constexpr uint32_t I2S_PAIR_SWAP = 0;
#endif

// ============================================================================
// TAREA 1: ADQUISICIÓN  —  [PDF 5.1 a]  (núcleo 0, prioridad más alta: no perder muestras)
//   Obtiene muestras a fs = 16 kHz (ADC o audio inyectado), mantiene un anillo de
//   N = 2048 muestras y cada HOP = 800 muestras nuevas entrega una trama
//   (traslape de 1248 muestras) a la tarea de procesamiento. (Con la fs variable del
//   EXTRA de Nyquist, el salto es fs/20 para conservar 20 espectros/s.)
//
//   ¿Por qué 20 espectros/s?  16000 muestras/s ÷ 800 muestras por trama = 20 tramas/s.
//   Cada trama sigue teniendo 2048 muestras (128 ms, Δf = 7.8125 Hz), pero comparte
//   1248 con la anterior: se actualiza más rápido sin perder resolución en frecuencia.
//
//   Anillo (buffer circular): ring[w] es donde se escribe la siguiente muestra; al llegar
//   al final vuelve a 0 (w & (N-1), N es potencia de 2). Así nunca se mueven datos:
//   solo se copian las 2048 muestras en orden cronológico cuando toca emitir una trama.
// ============================================================================
static void task_acquisition(void*) {
    static uint16_t ring[dsp::N];
    uint32_t w = 0, filled = 0, since = 0;       // índice de escritura, muestras válidas, muestras desde la última trama
    uint16_t seq = 0;                            // contador de trama (se detectan pérdidas en la PC)
    uint32_t epoch_seen = 0;
    uint8_t  src_cur = 0xFF;                     // 0xFF: aún no configurado (fuerza la configuración inicial)
    uint32_t fs_cur  = 0;
    AdcPlan  plan    = plan_for(dsp::FS);        // decimación y salto para la fs actual
    uint32_t dec_acc = 0, dec_cnt = 0;           // acumulador de decimación
    uint8_t  carry = 0; bool has_carry = false;  // byte suelto del audio inyectado
    static uint8_t adc_buf[ADC_READ_BYTES];
    static adc_continuous_data_t adc_parsed[ADC_READ_BYTES / SOC_ADC_DIGI_RESULT_BYTES];
    static uint8_t inj_buf[1024];

    // Añade una muestra (a fs) al anillo y, si corresponde, emite una trama.
    auto push = [&](uint16_t s) {
        ring[w] = s;
        w = (w + 1) & (dsp::N - 1);
        if (filled < dsp::N) filled++;
        since++;
        if (filled < dsp::N || since < plan.hop) return;   // hop = 800 a 16 kHz (dsp::HOP)
        since = 0;
        if (!g_streaming) return;                // sin streaming no se generan tramas
        const uint16_t this_seq = seq++;         // el id avanza aunque la trama se pierda
        // POOL DE BUFFERS CON COLAS: q_raw_free contiene los índices de los buffers libres.
        // Se toma uno, se llena y su índice viaja por q_raw a la tarea de procesamiento,
        // que lo devuelve a q_raw_free al terminar. Por la cola viaja 1 byte, no 4 KB.
        // Si no hay buffer libre (procesamiento atrasado) la trama se descarta y se cuenta;
        // como `seq` ya avanzó, la PC verá el salto en el contador (detección de pérdidas).
        uint8_t idx;
        if (xQueueReceive(q_raw_free, &idx, 0) != pdTRUE) { g_drop_acq = g_drop_acq + 1; return; }
        // Copia cronológica: la muestra más antigua está en ring[w]
        const size_t first = dsp::N - w;
        memcpy(raw_pool[idx].s, &ring[w], first * sizeof(uint16_t));
        memcpy(raw_pool[idx].s + first, ring, w * sizeof(uint16_t));
        RawMsg m{idx, this_seq};
        xQueueSend(q_raw, &m, 0);
    };

    for (;;) {
        // --- Reinicio de contadores solicitado (START / RESET_STATS) ---
        if (epoch_seen != g_epoch) { epoch_seen = g_epoch; seq = 0; g_drop_acq = 0; g_adc_ovf = 0; }

        // --- Aplicar la configuración pedida: fuente (ADC o PC) y fs ---
        // Al arrancar se abre el ADC a 16 kHz (Tabla 1). La GUI puede cambiar la fuente o,
        // como EXTRA para la demostración de Nyquist, la fs. En ambos casos se cierra el ADC,
        // se reabre con la nueva configuración y se vacía el anillo (no se mezclan muestras
        // de configuraciones distintas en una trama).
        const uint8_t  src    = g_source;
        const uint32_t fs_req = g_fs_req;
        if (src != src_cur || fs_req != fs_cur) {
            adc_close();
            plan   = plan_for(fs_req);
            adc_ok = (src == SRC_ADC) ? adc_open(plan.raw_fs) : true;
            uint8_t trash[64];                   // vaciar audio inyectado viejo
            while (xStreamBufferReceive(sb_inject, trash, sizeof(trash), 0) > 0) {}
            w = filled = since = 0; dec_acc = dec_cnt = 0; has_carry = false;
            src_cur = src;
            fs_cur  = fs_req;
            g_fs_act = fs_req;
        }

        if (src == SRC_ADC) {                    // [5.1 a] fuente obligatoria: ADC + DMA
            if (!adc_ok) { vTaskDelay(pdMS_TO_TICKS(100)); continue; }   // no abrió: se informa en las estadísticas
            uint32_t got = 0, nparsed = 0;
            if (adc_continuous_read(adc_handle, adc_buf, sizeof(adc_buf), &got, 100) != ESP_OK) continue;
            // adc_continuous_parse_data() decodifica el formato DMA de cualquier chip (ESP-IDF >= 5.4)
            if (adc_continuous_parse_data(adc_handle, adc_buf, got, adc_parsed, &nparsed) != ESP_OK) continue;
            for (uint32_t i = 0; i < nparsed; i++) {
                const adc_continuous_data_t& d = adc_parsed[i ^ I2S_PAIR_SWAP];   // orden cronológico
                if (!d.valid || d.channel != ADC_CH) continue;
                // A 16 kHz (práctica): promedio de pares. En la demostración de Nyquist: se toma
                // solo la primera de cada D muestras (muestreo puro, sin filtro digital).
                if (plan.average)  dec_acc += d.raw_data;
                else if (!dec_cnt) dec_acc  = d.raw_data;
                if (++dec_cnt >= plan.decim) {   // -> una muestra a fs
                    push((uint16_t)(plan.average ? (dec_acc + plan.decim / 2) / plan.decim : dec_acc));
                    dec_acc = dec_cnt = 0;
                }
            }
        } else {
            // EXTRA (no requerido): audio inyectado desde la PC, muestras de 12 bits en
            // uint16 little-endian. Pasan por la MISMA función push() que las del ADC.
            const size_t n = xStreamBufferReceive(sb_inject, inj_buf, sizeof(inj_buf), pdMS_TO_TICKS(20));
            size_t i = 0;
            if (has_carry && n > 0) { push((uint16_t)((carry | (inj_buf[0] << 8)) & 0x0FFF)); i = 1; has_carry = false; }
            for (; i + 1 < n; i += 2) push((uint16_t)((inj_buf[i] | (inj_buf[i + 1] << 8)) & 0x0FFF));
            if (i < n) { carry = inj_buf[i]; has_carry = true; }
        }
    }
}

// ============================================================================
// TAREA 2: PROCESAMIENTO  —  [PDF 5.1 b]  (núcleo 1, solo para ella)
//   Quita DC, aplica Hann, FFT, dBFS y cuantifica (dsp::SpectrumEngine) y arma
//   el paquete de la Tabla 3. Mide el tiempo de procesamiento por trama.
//
//   Corre en el núcleo 1 mientras adquisición y transmisión comparten el núcleo 0:
//   la FFT (~5 ms) nunca retrasa la lectura del ADC ni el puerto serie.
//   Presupuesto: llega una trama cada 50 ms, así que el procesamiento usa ~10 %.
//   [V5] El tiempo se mide con esp_timer_get_time() (resolución de 1 µs) alrededor
//   de engine.process(); se guardan la media y el máximo y se envían cada 1 s.
// ============================================================================
static void task_processing(void*) {
    uint64_t sum_us = 0; uint32_t count = 0, max_us = 0, epoch_seen = 0;
    for (;;) {
        RawMsg m;
        if (xQueueReceive(q_raw, &m, portMAX_DELAY) != pdTRUE) continue;

        if (epoch_seen != g_epoch) {             // reiniciar estadísticas propias
            epoch_seen = g_epoch; sum_us = 0; count = 0; max_us = 0;
            g_drop_tx = 0; g_proc_mean_us = 0; g_proc_max_us = 0;
        }

        uint8_t t;
        if (xQueueReceive(q_tx_free, &t, 0) != pdTRUE) {      // transmisión atrasada: se pierde la trama
            g_drop_tx = g_drop_tx + 1;
            xQueueSend(q_raw_free, &m.idx, 0);
            continue;
        }
        uint8_t* pkt = tx_pool[t];

        const int64_t t0 = esp_timer_get_time();
        engine.process(raw_pool[m.idx].s, pkt + 6);
        const uint32_t dt = (uint32_t)(esp_timer_get_time() - t0);

        // Cabecera de la Tabla 3 (6 bytes). Los campos de 16 bits van en little-endian:
        // primero el byte bajo (& 0xFF) y luego el alto (>> 8).
        pkt[0] = SYNC0; pkt[1] = SYNC_SPEC;                    // sincronía 0xAA 0x55
        pkt[2] = m.seq & 0xFF; pkt[3] = m.seq >> 8;            // número de trama
        pkt[4] = dsp::N_BINS & 0xFF; pkt[5] = dsp::N_BINS >> 8; // N_BINS = 1024

        // EXTRA (no requerido): forma de onda cruda para el osciloscopio de la GUI,
        // 1 de cada SCOPE_EVERY tramas y solo si la GUI lo pidió (extras.h).
        uint8_t si;
        if (g_scope && (m.seq % extras::SCOPE_EVERY) == 0 && xQueueReceive(q_sc_free, &si, 0) == pdTRUE) {
            extras::build_scope_packet(sc_pool[si], m.seq, raw_pool[m.idx].s + (dsp::N - extras::SCOPE_N), cal_mv);
            xQueueSend(q_sc, &si, 0);
        }

        xQueueSend(q_raw_free, &m.idx, 0);                     // devolver buffer crudo
        xQueueSend(q_tx, &t, 0);                               // entregar a transmisión

        sum_us += dt; count++;
        if (dt > max_us) max_us = dt;
        g_proc_mean_us = (uint32_t)(sum_us / count);
        g_proc_max_us  = max_us;
    }
}

// ============================================================================
// TAREA 3: TRANSMISIÓN / PUERTO SERIE  —  [PDF 5.1 c]  (única que toca Serial)
//   - Envía las tramas de q_tx (1030 bytes cada una, Tabla 3).
//   - Recibe comandos de la PC (START/STOP, fuente, audio inyectado).
//   - Cada 1 s envía el paquete de estadísticas (V5).
//   Ancho de banda (P4): 20 tramas/s × 1030 B × 10 bits = 206 kbps < 921.6 kbps.
//   Que solo esta tarea use Serial evita que dos tareas mezclen bytes de paquetes distintos.
// ============================================================================
enum RxState { RX_S0, RX_S1, RX_CMD, RX_LENL, RX_LENH, RX_PAY, RX_CHK };
static RxState rx_st = RX_S0;
static uint8_t rx_cmd, rx_chk, rx_pay[RX_MAX_PAYLOAD];
static uint16_t rx_len, rx_pos;

static void handle_command(uint8_t cmd, const uint8_t* pay, uint16_t len) {
    g_extras = true;                                           // la GUI está presente: se permiten extras
    switch (cmd) {
        case CMD_START:       g_epoch = g_epoch + 1; g_streaming = true;  break;
        case CMD_STOP:        g_streaming = false;                        break;
        case CMD_RESET_STATS: g_epoch = g_epoch + 1;                      break;
        case CMD_SET_SOURCE:  if (len >= 1 && pay[0] <= SRC_PC) g_source = pay[0]; break;
        case CMD_SCOPE:       g_scope = (len >= 1 && pay[0] != 0);         break;
        case CMD_SET_FS:                                       // EXTRA: fs en Hz, u32 little-endian
            if (len >= 4) {
                const uint32_t fs = pay[0] | (pay[1] << 8) | ((uint32_t)pay[2] << 16) | ((uint32_t)pay[3] << 24);
                if (fs >= FS_MIN && fs <= FS_MAX) g_fs_req = fs;              // cualquier valor en el rango
            }
            break;
        case CMD_SAMPLES:                                      // EXTRA: audio inyectado
            if (g_source != SRC_PC) break;                     // con la fuente ADC se ignora
            len &= ~1u;                                        // solo pares de bytes
            if (len == 0) break;
            if (xStreamBufferSpacesAvailable(sb_inject) >= len) xStreamBufferSend(sb_inject, pay, len, 0);
            else g_inj_over = g_inj_over + 1;                  // la PC envía más rápido que fs
            break;
    }
}

static void rx_byte(uint8_t b) {                               // máquina de estados del parser
    switch (rx_st) {
        case RX_S0:   if (b == CMD_SYNC0) rx_st = RX_S1; break;
        case RX_S1:   rx_st = (b == CMD_SYNC1) ? RX_CMD : (b == CMD_SYNC0 ? RX_S1 : RX_S0); break;
        case RX_CMD:  rx_cmd = b; rx_chk = b; rx_st = RX_LENL; break;
        case RX_LENL: rx_len = b; rx_chk += b; rx_st = RX_LENH; break;
        case RX_LENH:
            rx_len |= (uint16_t)b << 8; rx_chk += b; rx_pos = 0;
            if (rx_len > RX_MAX_PAYLOAD) rx_st = RX_S0;
            else rx_st = rx_len ? RX_PAY : RX_CHK;
            break;
        case RX_PAY:  rx_pay[rx_pos++] = b; rx_chk += b; if (rx_pos >= rx_len) rx_st = RX_CHK; break;
        case RX_CHK:  if (b == rx_chk) handle_command(rx_cmd, rx_pay, rx_len); rx_st = RX_S0; break;
    }
}

static void put_u32(uint8_t* p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }

static void send_stats() {
    uint8_t pkt[2 + 36 + 1];
    pkt[0] = SYNC0; pkt[1] = SYNC_STATS;
    // bits 0-2: fuente, streaming, fallo del ADC; bits 8-31: fs actual en Hz
    const uint32_t flags = (g_source & 1) | (g_streaming ? 2 : 0) | (adc_ok ? 0 : 4) | (g_fs_act << 8);
    const uint32_t v[9] = { (uint32_t)(millis()), g_frames_sent, g_proc_mean_us, g_proc_max_us,
                            g_drop_acq, g_drop_tx, g_inj_over, g_adc_ovf, flags };
    uint8_t chk = 0;
    for (int i = 0; i < 9; i++) put_u32(&pkt[2 + 4 * i], v[i]);
    for (int i = 0; i < 36; i++) chk += pkt[2 + i];
    pkt[38] = chk;
    Serial.write(pkt, sizeof(pkt));
}

static void task_serial(void*) {
    uint32_t last_stats = millis(), epoch_seen = 0;
    uint8_t tmp[256];
    for (;;) {
        if (epoch_seen != g_epoch) { epoch_seen = g_epoch; g_frames_sent = 0; g_inj_over = 0; }

        // 1) Recibir comandos / audio inyectado
        int avail;
        while ((avail = Serial.available()) > 0) {
            const int n = Serial.readBytes(tmp, avail > (int)sizeof(tmp) ? sizeof(tmp) : avail);
            for (int i = 0; i < n; i++) rx_byte(tmp[i]);
        }

        // 2) Transmitir una trama si hay alguna lista (espera máx. 2 ms)
        uint8_t t;
        if (xQueueReceive(q_tx, &t, pdMS_TO_TICKS(2)) == pdTRUE) {
            if (g_streaming) { Serial.write(tx_pool[t], FRAME_BYTES); g_frames_sent = g_frames_sent + 1; }
            xQueueSend(q_tx_free, &t, 0);
        }
        if (xQueueReceive(q_sc, &t, 0) == pdTRUE) {             // paquete de osciloscopio
            if (g_streaming) Serial.write(sc_pool[t], extras::SCOPE_BYTES);
            xQueueSend(q_sc_free, &t, 0);
        }

        // 3) Estadísticas cada 1 s
        if (millis() - last_stats >= 1000) { last_stats += 1000; if (g_extras) send_stats(); }
    }
}

// ============================================================================
// setup / loop
// ============================================================================
void setup() {
    Serial.setRxBufferSize(16384);        // el audio inyectado llega a ~32 kB/s
    Serial.setTxBufferSize(4096);
    Serial.begin(SERIAL_BAUD);

    engine.init();

    q_raw      = xQueueCreate(RAW_POOL, sizeof(RawMsg));
    q_raw_free = xQueueCreate(RAW_POOL, sizeof(uint8_t));
    q_tx       = xQueueCreate(TX_POOL, sizeof(uint8_t));
    q_tx_free  = xQueueCreate(TX_POOL, sizeof(uint8_t));
    q_sc       = xQueueCreate(SC_POOL, sizeof(uint8_t));
    q_sc_free  = xQueueCreate(SC_POOL, sizeof(uint8_t));
    for (uint8_t i = 0; i < RAW_POOL; i++) xQueueSend(q_raw_free, &i, 0);
    for (uint8_t i = 0; i < TX_POOL; i++)  xQueueSend(q_tx_free, &i, 0);
    for (uint8_t i = 0; i < SC_POOL; i++)  xQueueSend(q_sc_free, &i, 0);
    sb_inject = xStreamBufferCreate(16384, 1);

    extras::calibrate_table(ADC_CH, cal_mv);   // EXTRA: tabla código -> mV para el voltímetro

    // Las tres tareas, cada una fijada a su núcleo ("Pinned"):
    //   núcleo 0: serie (prio 3) y adquisición (prio 5, la más alta: el ADC no espera)
    //   núcleo 1: procesamiento (prio 4), así la FFT no compite con la E/S.
    const BaseType_t core_proc = (SOC_CPU_CORES_NUM > 1) ? 1 : 0;
    xTaskCreatePinnedToCore(task_serial,      "serial", 4096, nullptr, 3, nullptr, 0);
    xTaskCreatePinnedToCore(task_acquisition, "acq",    4096, nullptr, 5, nullptr, 0);
    xTaskCreatePinnedToCore(task_processing,  "proc",   6144, nullptr, 4, nullptr, core_proc);
}

void loop() {
    vTaskDelete(nullptr);                 // todo el trabajo ocurre en las tres tareas
}
