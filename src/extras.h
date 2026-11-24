/**
 * extras.h - Funciones EXTRA del firmware (NO las pide la práctica).
 *
 * Aquí está separado lo que se agregó para depurar el circuito analógico sin
 * osciloscopio ni multímetro (Extra A). Nada de esto interviene en la cadena
 * obligatoria (quitar DC -> Hann -> FFT -> dBFS -> 8 bits -> Tabla 3), y el
 * ESP32 solo envía estos paquetes si la GUI los pide explícitamente.
 *
 *   - calibrate_table(): tabla código del ADC -> milivoltios con la calibración
 *     de fábrica (eFuse), para que la GUI muestre voltios reales (voltímetro).
 *   - build_scope_packet(): paquete 0xAA 0x57 con 1024 muestras crudas del ADC
 *     (osciloscopio). Formato:
 *       [0xAA 0x57][seq u16][n u16][cal_mV[5] u16][x[0..n-1] u16][checksum u8]
 */
#pragma once
#include <stdint.h>
#include <string.h>
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"

namespace extras {

constexpr int    SCOPE_N     = 1024;                          // muestras por paquete (64 ms)
constexpr size_t SCOPE_BYTES = 2 + 4 + 10 + 2 * SCOPE_N + 1;  // 2065 bytes
constexpr int    SCOPE_EVERY = 4;                             // 1 de cada 4 tramas -> 5 paquetes/s

/** Llena cal_mv[i] con el voltaje (mV) de los códigos 0, 1024, 2048, 3072 y 4095. */
inline void calibrate_table(adc_channel_t ch, uint16_t cal_mv[5]) {
    adc_cali_handle_t cali = nullptr;
    esp_err_t err = ESP_FAIL;
#if ADC_CALI_SCHEME_CURVE_FITTING_SUPPORTED          // ESP32-S3, C3...
    adc_cali_curve_fitting_config_t c = {};
    c.unit_id = ADC_UNIT_1; c.chan = ch; c.atten = ADC_ATTEN_DB_12; c.bitwidth = ADC_BITWIDTH_12;
    err = adc_cali_create_scheme_curve_fitting(&c, &cali);
#elif ADC_CALI_SCHEME_LINE_FITTING_SUPPORTED         // ESP32 clásico
    (void)ch;
    adc_cali_line_fitting_config_t c = {};
    c.unit_id = ADC_UNIT_1; c.atten = ADC_ATTEN_DB_12; c.bitwidth = ADC_BITWIDTH_12;
#if CONFIG_IDF_TARGET_ESP32
    c.default_vref = 1100;                           // si el eFuse no trae Vref
#endif
    err = adc_cali_create_scheme_line_fitting(&c, &cali);
#endif
    if (err != ESP_OK || !cali) return;              // sin calibración: queda la tabla aproximada
    const int codes[5] = {0, 1024, 2048, 3072, 4095};
    for (int i = 0; i < 5; i++) {
        int mv = 0;
        if (adc_cali_raw_to_voltage(cali, codes[i], &mv) == ESP_OK) cal_mv[i] = (uint16_t)mv;
    }
}

/** Arma en `sp` (SCOPE_BYTES bytes) el paquete de osciloscopio con las SCOPE_N muestras de `x`. */
inline void build_scope_packet(uint8_t* sp, uint16_t seq, const uint16_t* x, const uint16_t cal_mv[5]) {
    sp[0] = 0xAA; sp[1] = 0x57;
    sp[2] = seq & 0xFF;     sp[3] = seq >> 8;
    sp[4] = SCOPE_N & 0xFF; sp[5] = SCOPE_N >> 8;
    for (int i = 0; i < 5; i++) { sp[6 + 2 * i] = cal_mv[i] & 0xFF; sp[7 + 2 * i] = cal_mv[i] >> 8; }
    memcpy(sp + 16, x, 2 * SCOPE_N);                 // el ESP32 es little-endian
    uint8_t chk = 0;
    for (size_t i = 2; i < SCOPE_BYTES - 1; i++) chk += sp[i];
    sp[SCOPE_BYTES - 1] = chk;
}

}  // namespace extras
