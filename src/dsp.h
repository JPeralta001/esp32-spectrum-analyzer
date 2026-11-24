/**
 * dsp.h - Cadena de procesamiento de la Práctica 2 (SIN dependencias de Arduino/ESP-IDF)
 *
 *   x[n] (12 bits) -> quitar DC -> ventana de Hann -> FFT (N=2048) -> |X[k]|
 *                  -> dBFS -> saturar a [-120, 0] dB -> cuantificar a 8 bits
 *
 * Las ecuaciones (1)-(9) del PDF están marcadas en los comentarios.
 * Al no depender del hardware, este mismo archivo se compila en la PC
 * (tests/host_dsp_main.cpp) para verificarlo contra NumPy.
 *
 * La FFT es una radix-2 (decimación en el tiempo) propia, en float, con tablas de
 * factores de giro precalculadas: no depende de ninguna biblioteca externa.
 */
#pragma once
#include <stdint.h>
#include <math.h>

namespace dsp {

// ---- Parámetros obligatorios (Tabla 1) -------------------------------------
constexpr int   FS     = 16000;          // frecuencia de muestreo [Hz]
constexpr int   N      = 2048;           // tamaño de la FFT
constexpr int   LOG2N  = 11;             // log2(N)
constexpr int   N_BINS = N / 2;          // bins transmitidos (0 .. fs/2 - df)
constexpr int   HOP    = 800;            // muestras nuevas por trama (20 espectros/s)
constexpr float A_FS   = 2048.0f;        // amplitud del seno de plena escala [cuentas]
// Ec. (6): un seno de amplitud A centrado en un bin produce |X[k]| = A·N/2 (la energía se
// reparte entre +f y −f) multiplicado por la ganancia coherente de Hann (≈ 0.5):
//   X_REF = A_FS · N/2 · 0.5 = 2048·2048/4 = 2^20 = 1 048 576   ->  ese seno da 0 dBFS.
constexpr float X_REF  = A_FS * N / 4.0f;
constexpr float EPS    = 1e-12f;         // Ec. (7)
constexpr float D_MIN  = -120.0f;        // Ec. (8) [dB]
constexpr float D_MAX  = 0.0f;           // Ec. (8) [dB]

class SpectrumEngine {
public:
    /** Precalcula ventana de Hann, factores de giro y tabla de bit-reversal. */
    void init() {
        const double K_2PI = 6.283185307179586476925286766559;  // (TWO_PI ya es macro de Arduino.h)
        // Ec. (2): w[n] = 0.5 * (1 - cos(2*pi*n/(N-1)))
        // La ventana vale 0 en los extremos y 1 en el centro: suaviza el "corte" de la trama
        // (la FFT supone que la trama se repite) y así reduce la fuga espectral.
        // Se calcula UNA vez (en double) y se guarda: en cada trama solo se multiplica.
        for (int n = 0; n < N; n++)
            win_[n] = (float)(0.5 * (1.0 - cos(K_2PI * n / (N - 1))));
        // Factores de giro W_N^k = exp(-j 2 pi k / N), k = 0..N/2-1
        for (int k = 0; k < N / 2; k++) {
            cos_[k] = (float)cos(K_2PI * k / N);
            sin_[k] = (float)sin(K_2PI * k / N);
        }
        // Permutación bit-reversal: la FFT radix-2 "in-place" necesita la entrada ordenada
        // invirtiendo los 11 bits del índice (p. ej. 1 = 00000000001 -> 10000000000 = 1024).
        for (int i = 0; i < N; i++) {
            int r = 0;
            for (int b = 0; b < LOG2N; b++)
                if (i & (1 << b)) r |= 1 << (LOG2N - 1 - b);
            rev_[i] = (uint16_t)r;
        }
    }

    /**
     * Procesa UNA trama.
     * @param x  N muestras crudas del ADC (códigos 0..4095)
     * @param q  salida: N_BINS bytes cuantificados q[0..1023]
     */
    void process(const uint16_t* x, uint8_t* q) {
        // Paso 1, Ec. (1): restar la media de la trama (elimina DC)
        uint32_t sum = 0;                         // 2048*4095 < 2^24: exacto en float
        for (int n = 0; n < N; n++) sum += x[n];
        const float mean = (float)sum / (float)N;

        // Paso 2, Ec. (2): ventana de Hann.  (Se hace en el mismo lazo que el Paso 1.)
        for (int n = 0; n < N; n++) {
            re_[n] = ((float)x[n] - mean) * win_[n];
            im_[n] = 0.0f;
        }

        // Paso 3, Ec. (3): FFT de N puntos -> X[k] complejo en (re_[k], im_[k])
        // Cada X[k] corresponde a f_k = k·fs/N = k·7.8125 Hz (Ec. 4).
        fft();

        // Pasos 4-7: magnitud, dBFS, saturación y cuantificación.
        // Solo k < N/2 = 1024: la señal es real, así que X[N−k] = X*[k] (la otra mitad
        // es un espejo y no aporta información). Los bins cubren 0 .. 7992.19 Hz.
        constexpr float SCALE = 255.0f / (D_MAX - D_MIN);          // Ec. (9)
        for (int k = 0; k < N_BINS; k++) {
            const float mag = sqrtf(re_[k] * re_[k] + im_[k] * im_[k]);   // Ec. (5)
            float db = 20.0f * log10f(mag / X_REF + EPS);                 // Ec. (7)
            if (db < D_MIN) db = D_MIN;                                   // Ec. (8)
            if (db > D_MAX) db = D_MAX;
            // Ec. (9): [-120, 0] dB -> [0, 255]. Un escalón = 120/255 = 0.47 dB (P3).
            // floor = truncar, como pide el PDF: el error queda en [0, 0.47) dB.
            const float v = (db - D_MIN) * SCALE;
            q[k] = (uint8_t)floorf(v + QUANT_GUARD);
        }
    }

private:
    // Guarda numérica: evita que el ruido de redondeo de float (~1e-5) haga caer
    // un valor "exacto" (p. ej. -40.000000 dB -> 169.99999) en el escalón inferior.
    // Equivale a 0.0005 dB: despreciable frente al paso de cuantificación (0.47 dB).
    static constexpr float QUANT_GUARD = 1e-3f;

    float    win_[N];
    float    cos_[N / 2];
    float    sin_[N / 2];
    uint16_t rev_[N];
    float    re_[N];
    float    im_[N];

    /**
     * FFT radix-2 de decimación en el tiempo (Cooley-Tukey), in-place sobre (re_, im_).
     *
     * Idea: una DFT de N puntos se parte en dos DFT de N/2 (muestras pares e impares),
     * y así sucesivamente hasta DFT de 2 puntos. Son log2(2048) = 11 etapas de N/2
     * "mariposas" cada una -> N/2·log2(N) ≈ 11 000 multiplicaciones complejas, contra
     * N² ≈ 4.2 millones de la DFT directa (Ec. 3). Por eso tarda ~5 ms en el ESP32.
     *
     * Mariposa: con W = e^{-j2πk/len} (factor de giro, precalculado en cos_/sin_):
     *     X[a] = X[a] + W·X[b]
     *     X[b] = X[a] − W·X[b]
     */
    void fft() {
        for (int i = 0; i < N; i++) {                 // reordenar por bit-reversal
            const int j = rev_[i];
            if (j > i) {
                float t = re_[i]; re_[i] = re_[j]; re_[j] = t;
                t = im_[i]; im_[i] = im_[j]; im_[j] = t;
            }
        }
        for (int len = 2; len <= N; len <<= 1) {      // etapas de mariposas
            const int half = len >> 1;
            const int step = N / len;
            for (int i = 0; i < N; i += len) {
                for (int j = 0, k = 0; j < half; j++, k += step) {
                    const float wr = cos_[k], wi = -sin_[k];   // e^{-j...}
                    const int a = i + j, b = a + half;
                    const float tr = re_[b] * wr - im_[b] * wi;
                    const float ti = re_[b] * wi + im_[b] * wr;
                    re_[b] = re_[a] - tr;  im_[b] = im_[a] - ti;
                    re_[a] += tr;          im_[a] += ti;
                }
            }
        }
    }
};

}  // namespace dsp
