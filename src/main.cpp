/**
 * ESP32 Spectrum Analyzer - Electret Microphone Version (ADC)
 * ADC Audio → FFT → Binary Serial Protocol for Python GUI
 *
 * Hardware: Electret mic + 2.2kΩ load resistor → GPIO 36 (ADC1_CH0)
 * Requiere preamplificador para mejor SNR (MAX4466, MAX9814, LM358, etc.)
 */

#include <Arduino.h>
#include <ArduinoFFT.h>
#include <driver/adc.h>
#include <driver/adc_continuous.h>
#include <soc/adc_channel.h>

// ========== CONFIG ==========
#define SAMPLE_RATE     16000
#define FFT_SIZE        1024
#define ADC_CHANNEL     ADC_CHANNEL_0      // GPIO 36 (VP)
#define ADC_UNIT        ADC_UNIT_1
#define ADC_ATTEN       ADC_ATTEN_DB_11    // 0-3.3V range
#define ADC_BITWIDTH    ADC_BITWIDTH_12BIT
#define READ_BUF_SIZE   256                // Bytes per read

// Protocol bytes
#define MAGIC       0xAA
#define PKT_SPEC    0x10
#define PKT_PEAKS   0x11
#define CMD_START   0x01
#define CMD_STOP    0x02
#define CMD_PING    0x0F

// ========== GLOBALS ==========
ArduinoFFT<float> FFT = ArduinoFFT<float>(nullptr, nullptr, FFT_SIZE, SAMPLE_RATE);
float fft_input[FFT_SIZE];
float fft_imag[FFT_SIZE];
int16_t fft_buffer[FFT_SIZE];
uint16_t fft_idx = 0;
bool streaming = false;

// ADC Continuous handle
adc_continuous_handle_t adc_handle = NULL;

// ========== HELPERS ==========
inline uint8_t checksum(uint8_t cmd, uint16_t len, const uint8_t* data) {
    uint8_t sum = cmd + (len & 0xFF) + (len >> 8);
    for (uint16_t i = 0; i < len; i++) sum += data[i];
    return sum;
}

void send_packet(uint8_t cmd, const uint8_t* data, uint16_t len) {
    uint8_t cs = checksum(cmd, len, data);
    Serial.write(MAGIC); Serial.write(cmd);
    Serial.write(len & 0xFF); Serial.write(len >> 8);
    Serial.write(data, len); Serial.write(cs);
    Serial.flush();
}

void send_spectrum(float* mag_db) {
    const uint16_t bins = 512;  // 0-4kHz
    uint8_t pkt[6 + bins * 4];
    uint8_t* p = pkt;
    *p++ = SAMPLE_RATE & 0xFF; *p++ = SAMPLE_RATE >> 8;
    *p++ = FFT_SIZE & 0xFF;    *p++ = FFT_SIZE >> 8;
    *p++ = bins & 0xFF;        *p++ = bins >> 8;
    for (uint16_t i = 0; i < bins; i++) {
        uint32_t bits = *reinterpret_cast<uint32_t*>(&mag_db[i]);
        *p++ = bits; *p++ = bits >> 8; *p++ = bits >> 16; *p++ = bits >> 24;
    }
    send_packet(PKT_SPEC, pkt, sizeof(pkt));
}

void send_peaks(float* mag_db) {
    float peaks_f[8]; float peaks_m[8]; uint8_t n = 0;
    for (uint16_t i = 3; i < FFT_SIZE/2 - 3 && n < 8; i++) {
        if (mag_db[i] > -40 && mag_db[i] > mag_db[i-1] && mag_db[i] > mag_db[i+1] &&
            mag_db[i] > mag_db[i-2] && mag_db[i] > mag_db[i+2] && mag_db[i] > mag_db[i-3] && mag_db[i] > mag_db[i+3]) {
            peaks_f[n] = i * (SAMPLE_RATE / (float)FFT_SIZE);
            peaks_m[n] = mag_db[i];
            n++;
        }
    }
    uint8_t pkt[1 + n * 8]; pkt[0] = n;
    for (uint8_t i = 0; i < n; i++) {
        uint32_t fb = *reinterpret_cast<uint32_t*>(&peaks_f[i]);
        uint32_t mb = *reinterpret_cast<uint32_t*>(&peaks_m[i]);
        pkt[1+i*8+0] = fb; pkt[1+i*8+1] = fb>>8; pkt[1+i*8+2] = fb>>16; pkt[1+i*8+3] = fb>>24;
        pkt[1+i*8+4] = mb; pkt[1+i*8+5] = mb>>8; pkt[1+i*8+6] = mb>>16; pkt[1+i*8+7] = mb>>24;
    }
    send_packet(PKT_PEAKS, pkt, 1 + n * 8);
}

// ========== ADC INIT ==========
void adc_init() {
    // ADC Continuous configuration
    adc_continuous_handle_cfg_t adc_config = {
        .max_store_buf_size = READ_BUF_SIZE * 4,
        .conv_frame_size = READ_BUF_SIZE,
    };
    ESP_ERROR_CHECK(adc_continuous_new_handle(&adc_config, &adc_handle));

    // ADC Channel config
    adc_continuous_config_t dig_cfg = {
        .pattern_num = 1,
        .adc_pattern = (adc_digi_pattern_config_t[]){
            {
                .atten = ADC_ATTEN,
                .channel = ADC_CHANNEL,
                .unit = ADC_UNIT,
                .bit_width = ADC_BITWIDTH,
            }
        },
        .sample_freq_hz = SAMPLE_RATE,
        .conv_mode = ADC_CONV_SINGLE_UNIT_1,
        .format = ADC_DIGI_OUTPUT_FORMAT_TYPE1,
    };
    ESP_ERROR_CHECK(adc_continuous_config(adc_handle, &dig_cfg));
    ESP_ERROR_CHECK(adc_continuous_start(adc_handle));

    Serial.printf("ADC initialized: GPIO %d, %d Hz, 12-bit\n",
                  (ADC_CHANNEL == ADC_CHANNEL_0) ? 36 :
                  (ADC_CHANNEL == ADC_CHANNEL_3) ? 39 :
                  (ADC_CHANNEL == ADC_CHANNEL_6) ? 34 :
                  (ADC_CHANNEL == ADC_CHANNEL_7) ? 35 : 32,
                  SAMPLE_RATE);
}

// ========== SERIAL COMMANDS ==========
void handle_cmd(uint8_t cmd) {
    if (cmd == CMD_START) streaming = true;
    else if (cmd == CMD_STOP) streaming = false;
    else if (cmd == CMD_PING) send_packet(0x1F, nullptr, 0);
}

// ========== SETUP ==========
void setup() {
    Serial.begin(115200);
    delay(500);
    adc_init();
    Serial.println("ESP32 Spectrum Ready (ADC Electret)");
}

// ========== LOOP ==========
void loop() {
    // Handle serial commands
    while (Serial.available() >= 4) {
        if (Serial.read() == MAGIC) {
            uint8_t cmd = Serial.read();
            uint16_t len = Serial.read() | (Serial.read() << 8);
            if (len == 0) { handle_cmd(cmd); continue; }
            uint8_t data[64], cs = 0;
            for (uint16_t i = 0; i < len && i < 64; i++) { data[i] = Serial.read(); cs += data[i]; }
            uint8_t rcs = Serial.read();
            cs += cmd + (len & 0xFF) + (len >> 8);
            if (cs == rcs) handle_cmd(cmd);
        }
    }

    // Read ADC continuous data
    uint8_t raw_data[READ_BUF_SIZE];
    uint32_t bytes_read = 0;
    esp_err_t ret = adc_continuous_read(adc_handle, raw_data, READ_BUF_SIZE, &bytes_read, 10);

    if (ret != ESP_OK || bytes_read == 0) return;

    // Parse ADC continuous output (TYPE1 format: 12-bit per sample, 2 bytes each)
    // Each sample: 12-bit data in lower 12 bits of 16-bit word
    int samples = bytes_read / 2;
    if (samples == 0) return;

    uint16_t* adc_samples = (uint16_t*)raw_data;

    for (int i = 0; i < samples; i++) {
        // Convert 12-bit ADC (0-4095) to signed 16-bit (-32768 to 32767)
        // Center at 2048 (1.65V), scale to 16-bit range
        int16_t sample = (int16_t)((adc_samples[i] - 2048) * 16);
        fft_buffer[fft_idx++] = sample;

        if (fft_idx >= FFT_SIZE) {
            // Compute FFT
            for (int j = 0; j < FFT_SIZE; j++) {
                fft_input[j] = fft_buffer[j] / 32768.0f;
                fft_imag[j] = 0;
            }
            // Hanning window
            for (int j = 0; j < FFT_SIZE; j++)
                fft_input[j] *= 0.5f - 0.5f * cosf(2 * PI * j / (FFT_SIZE - 1));

            FFT.compute(fft_input, fft_imag, FFT_SIZE, FFT_FORWARD);

            // Magnitude in dB
            float mag_db[FFT_SIZE/2];
            for (int j = 0; j < FFT_SIZE/2; j++) {
                float m = sqrtf(fft_input[j]*fft_input[j] + fft_imag[j]*fft_imag[j]);
                mag_db[j] = m > 0 ? 20 * log10f(m) : -100;
            }

            if (streaming) {
                send_spectrum(mag_db);
                send_peaks(mag_db);
            }
            fft_idx = 0;
        }
    }
}