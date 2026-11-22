/**
 * ESP32 Spectrum Analyzer - Minimal Firmware (~300 lines)
 * I2S Audio → FFT → Binary Serial Protocol for Python GUI
 */

#include <Arduino.h>
#include <driver/i2s.h>
#include <ArduinoFFT.h>

// ========== CONFIG ==========
#define SAMPLE_RATE     16000
#define FFT_SIZE        1024
#define I2S_WS          25
#define I2S_SCK         26
#define I2S_SD          22
#define I2S_PORT        I2S_NUM_0
#define BUFFER_SIZE     256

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
int16_t audio_buffer[BUFFER_SIZE];
int16_t fft_buffer[FFT_SIZE];
uint16_t fft_idx = 0;
bool streaming = false;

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
    // Send first 512 bins (0-4kHz)
    const uint16_t bins = 512;
    uint8_t pkt[6 + bins * 4];
    uint8_t* p = pkt;
    *p++ = SAMPLE_RATE & 0xFF; *p++ = SAMPLE_RATE >> 8;
    *p++ = FFT_SIZE & 0xFF;  *p++ = FFT_SIZE >> 8;
    *p++ = bins & 0xFF;      *p++ = bins >> 8;
    for (uint16_t i = 0; i < bins; i++) {
        uint32_t bits = *reinterpret_cast<uint32_t*>(&mag_db[i]);
        *p++ = bits; *p++ = bits >> 8; *p++ = bits >> 16; *p++ = bits >> 24;
    }
    send_packet(PKT_SPEC, pkt, sizeof(pkt));
}

void send_peaks(float* mag_db) {
    // Find top 8 peaks above -40dB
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

// ========== I2S INIT ==========
void i2s_init() {
    i2s_config_t cfg = {
        .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
        .sample_rate = SAMPLE_RATE,
        .bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT,
        .channel_format = I2S_CHANNEL_FMT_ONLY_LEFT,
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count = 4, .dma_buf_len = BUFFER_SIZE,
        .use_apll = false, .tx_desc_auto_clear = false, .fixed_mclk = 0
    };
    i2s_pin_config_t pins = { .bck_io_num = I2S_SCK, .ws_io_num = I2S_WS,
                              .data_out_num = I2S_PIN_NO_CHANGE, .data_in_num = I2S_SD };
    i2s_driver_install(I2S_PORT, &cfg, 0, NULL);
    i2s_set_pin(I2S_PORT, &pins);
    i2s_start(I2S_PORT);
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
    i2s_init();
    Serial.println("ESP32 Spectrum Ready");
}

// ========== LOOP ==========
void loop() {
    // Handle serial commands
    while (Serial.available() >= 4) {
        if (Serial.read() == MAGIC) {
            uint8_t cmd = Serial.read();
            uint16_t len = Serial.read() | (Serial.read() << 8);
            if (len == 0) { handle_cmd(cmd); continue; }
            uint8_t data[64], cs = 0; // small buffer for commands
            for (uint16_t i = 0; i < len && i < 64; i++) { data[i] = Serial.read(); cs += data[i]; }
            uint8_t rcs = Serial.read();
            cs += cmd + (len & 0xFF) + (len >> 8);
            if (cs == rcs) handle_cmd(cmd);
        }
    }

    // Read I2S audio
    size_t bytes = 0;
    i2s_read(I2S_PORT, audio_buffer, sizeof(audio_buffer), &bytes, 10);
    int samples = bytes / 2;
    if (samples == 0) return;

    // Accumulate into FFT buffer
    for (int i = 0; i < samples; i++) {
        fft_buffer[fft_idx++] = audio_buffer[i];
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