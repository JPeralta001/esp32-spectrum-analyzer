#include "audio/i2s_manager.h"

#if DEBUG_ENABLED
#define LOG_E(fmt, ...) Serial.printf("[E][%s] " fmt "\n", LOG_TAG, ##__VA_ARGS__)
#define LOG_W(fmt, ...) Serial.printf("[W][%s] " fmt "\n", LOG_TAG, ##__VA_ARGS__)
#define LOG_I(fmt, ...) Serial.printf("[I][%s] " fmt "\n", LOG_TAG, ##__VA_ARGS__)
#define LOG_D(fmt, ...) if (DEBUG_LEVEL >= 4) Serial.printf("[D][%s] " fmt "\n", LOG_TAG, ##__VA_ARGS__)
#else
#define LOG_E(fmt, ...)
#define LOG_W(fmt, ...)
#define LOG_I(fmt, ...)
#define LOG_D(fmt, ...)
#endif

// ============================================================================
// I2SManager Implementation-
// ============================================================================

I2SManager::I2SManager() {
    // Initialize I2S configuration
    _i2s_config = {
        .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
        .sample_rate = _sample_rate,
        .bits_per_sample = I2S_BITS_PER_SAMPLE,
        .channel_format = I2S_CHANNEL_FMT,
        .communication_format = I2S_COMM_FORMAT,
        .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count = I2S_DMA_BUF_COUNT,
        .dma_buf_len = I2S_DMA_BUF_LEN,
        .use_apll = false,
        .tx_desc_auto_clear = false,
        .fixed_mclk = 0
    };

    _pin_config = {
        .bck_io_num = I2S_SCK_PIN,
        .ws_io_num = I2S_WS_PIN,
        .data_out_num = I2S_PIN_NO_CHANGE,
        .data_in_num = I2S_SD_PIN
    };

    _gain_factor = powf(10.0f, _gain_db / 20.0f);
}

I2SManager::~I2SManager() {
    stop();
    if (_initialized) {
        i2s_driver_uninstall(I2S_PORT);
        _initialized = false;
    }

    // Free DMA buffers
    for (int i = 0; i < I2S_DMA_BUF_COUNT; i++) {
        if (_dma_buffers[i]) {
            free(_dma_buffers[i]);
            _dma_buffers[i] = nullptr;
        }
    }
}

bool I2SManager::begin() {
    if (_initialized) {
        LOG_W("I2S already initialized");
        return true;
    }

    LOG_I("Initializing I2S on port %d", I2S_PORT);
    LOG_I("Sample rate: %d Hz, Pins: WS=%d SCK=%d SD=%d",
          _sample_rate, I2S_WS_PIN, I2S_SCK_PIN, I2S_SD_PIN);

    // Allocate DMA buffers
    for (int i = 0; i < I2S_DMA_BUF_COUNT; i++) {
        _dma_buffers[i] = (int16_t*)heap_caps_malloc(DMA_BUFFER_BYTES, MALLOC_CAP_DMA);
        if (!_dma_buffers[i]) {
            LOG_E("Failed to allocate DMA buffer %d", i);
            // Free previously allocated
            for (int j = 0; j < i; j++) {
                free(_dma_buffers[j]);
                _dma_buffers[j] = nullptr;
            }
            return false;
        }
    }

    // Install driver
    if (!_installDriver()) {
        return false;
    }

    // Set pins
    if (!_setPins()) {
        return false;
    }

    _initialized = true;
    LOG_I("I2S initialized successfully");
    return true;
}

bool I2SManager::_installDriver() {
    esp_err_t err = i2s_driver_install(I2S_PORT, &_i2s_config, 0, NULL);
    if (err != ESP_OK) {
        LOG_E("Failed to install I2S driver: %s", esp_err_to_name(err));
        return false;
    }
    return true;
}

bool I2SManager::_setPins() {
    esp_err_t err = i2s_set_pin(I2S_PORT, &_pin_config);
    if (err != ESP_OK) {
        LOG_E("Failed to set I2S pins: %s", esp_err_to_name(err));
        return false;
    }
    return true;
}

bool I2SManager::start() {
    if (!_initialized) {
        LOG_E("I2S not initialized");
        return false;
    }

    if (_running) {
        LOG_W("I2S already running");
        return true;
    }

    esp_err_t err = i2s_start(I2S_PORT);
    if (err != ESP_OK) {
        LOG_E("Failed to start I2S: %s", esp_err_to_name(err));
        return false;
    }

    _running = true;
    _overrun_count = 0;
    _underrun_count = 0;
    _total_frames = 0;

    LOG_I("I2S started");
    return true;
}

void I2SManager::stop() {
    if (!_running) return;

    esp_err_t err = i2s_stop(I2S_PORT);
    if (err != ESP_OK) {
        LOG_E("Failed to stop I2S: %s", esp_err_to_name(err));
    }

    _running = false;
    LOG_I("I2S stopped");
}

bool I2SManager::read(AudioBuffer* buffer, uint32_t timeout_ms) {
    if (!_running || !buffer) return false;

    size_t bytes_read = 0;
    esp_err_t err = i2s_read(I2S_PORT,
                             _dma_buffers[_current_dma_buffer],
                             DMA_BUFFER_BYTES,
                             &bytes_read,
                             pdMS_TO_TICKS(timeout_ms));

    if (err != ESP_OK) {
        if (err == ESP_ERR_TIMEOUT) {
            _underrun_count++;
            return false;
        }
        LOG_E("I2S read error: %s", esp_err_to_name(err));
        return false;
    }

    uint32_t samples_read = bytes_read / sizeof(int16_t);

    if (samples_read == 0) {
        _underrun_count++;
        return false;
    }

    // Apply gain
    _applyGain(_dma_buffers[_current_dma_buffer], samples_read);

    // Handle calibration
    if (_calibrating) {
        _updateCalibration(_dma_buffers[_current_dma_buffer], samples_read);
    }

    // Fill output buffer (circular buffer approach for FFT_SIZE)
    static int16_t circular_buffer[FFT_SIZE];
    static uint32_t circular_index = 0;

    for (uint32_t i = 0; i < samples_read; i++) {
        circular_buffer[circular_index] = _dma_buffers[_current_dma_buffer][i];
        circular_index = (circular_index + 1) % FFT_SIZE;
    }

    // Copy to output buffer when we have enough samples
    if (_total_frames * I2S_DMA_BUF_LEN >= FFT_SIZE) {
        // Copy last FFT_SIZE samples
        for (int i = 0; i < FFT_SIZE; i++) {
            int idx = (circular_index + i) % FFT_SIZE;
            buffer->samples[i] = circular_buffer[idx];
        }
        buffer->sample_count = FFT_SIZE;
        buffer->timestamp_us = micros();
        buffer->valid = true;
    } else {
        buffer->valid = false;
        buffer->sample_count = samples_read;
    }

    _total_frames++;

    // Rotate DMA buffer
    _current_dma_buffer = (_current_dma_buffer + 1) % I2S_DMA_BUF_COUNT;

    return buffer->valid;
}

bool I2SManager::readNonBlocking(AudioBuffer* buffer) {
    if (!_running || !buffer) return false;

    size_t bytes_read = 0;
    esp_err_t err = i2s_read(I2S_PORT,
                             _dma_buffers[_current_dma_buffer],
                             DMA_BUFFER_BYTES,
                             &bytes_read,
                             0);  // Non-blocking

    if (err != ESP_OK || bytes_read == 0) {
        return false;
    }

    uint32_t samples_read = bytes_read / sizeof(int16_t);
    _applyGain(_dma_buffers[_current_dma_buffer], samples_read);

    if (_calibrating) {
        _updateCalibration(_dma_buffers[_current_dma_buffer], samples_read);
    }

    // Simple approach: return true when we have a full FFT frame
    static int16_t circular_buffer[FFT_SIZE];
    static uint32_t circular_index = 0;
    static uint32_t frames_accumulated = 0;

    for (uint32_t i = 0; i < samples_read; i++) {
        circular_buffer[circular_index] = _dma_buffers[_current_dma_buffer][i];
        circular_index = (circular_index + 1) % FFT_SIZE;
    }

    frames_accumulated += samples_read;

    if (frames_accumulated >= FFT_SIZE) {
        for (int i = 0; i < FFT_SIZE; i++) {
            int idx = (circular_index + i) % FFT_SIZE;
            buffer->samples[i] = circular_buffer[idx];
        }
        buffer->sample_count = FFT_SIZE;
        buffer->timestamp_us = micros();
        buffer->valid = true;
        frames_accumulated = 0;
        _total_frames++;
        _current_dma_buffer = (_current_dma_buffer + 1) % I2S_DMA_BUF_COUNT;
        return true;
    }

    buffer->valid = false;
    return false;
}

bool I2SManager::setSampleRate(uint32_t sample_rate) {
    if (_running) {
        LOG_E("Cannot change sample rate while running");
        return false;
    }

    if (sample_rate < 8000 || sample_rate > 48000) {
        LOG_E("Invalid sample rate: %d", sample_rate);
        return false;
    }

    _sample_rate = sample_rate;
    _i2s_config.sample_rate = sample_rate;

    if (_initialized) {
        i2s_driver_uninstall(I2S_PORT);
        if (!_installDriver()) return false;
        if (!_setPins()) return false;
    }

    LOG_I("Sample rate set to %d Hz", sample_rate);
    return true;
}

void I2SManager::setGainDb(float gain_db) {
    _gain_db = constrain(gain_db, -20.0f, 20.0f);
    _gain_factor = powf(10.0f, _gain_db / 20.0f);
    LOG_D("Gain set to %.1f dB (factor: %.3f)", _gain_db, _gain_factor);
}

void I2SManager::_applyGain(int16_t* samples, size_t count) {
    if (_gain_factor == 1.0f) return;

    for (size_t i = 0; i < count; i++) {
        int32_t scaled = (int32_t)(samples[i] * _gain_factor);
        samples[i] = constrain(scaled, -32768, 32767);
    }
}

float I2SManager::_calculateRmsDb(const int16_t* samples, size_t count) {
    if (count == 0) return -100.0f;

    float sum_sq = 0.0f;
    for (size_t i = 0; i < count; i++) {
        float val = samples[i] / 32768.0f;  // Normalize to [-1, 1]
        sum_sq += val * val;
    }

    float rms = sqrtf(sum_sq / count);
    if (rms <= 0.0f) return -100.0f;

    return 20.0f * log10f(rms);
}

void I2SManager::_updateCalibration(const int16_t* samples, size_t count) {
    float rms_db = _calculateRmsDb(samples, count);
    _calibration_sum += rms_db;
    _calibration_frames++;

    if (_calibration_frames >= _calibration_target) {
        _noise_floor_db = (_calibration_sum / _calibration_frames) + NOISE_FLOOR_OFFSET;
        _calibrating = false;
        LOG_I("Calibration complete. Noise floor: %.1f dB", _noise_floor_db);
    }
}

void I2SManager::startCalibration(uint32_t num_frames) {
    _calibrating = true;
    _calibration_frames = 0;
    _calibration_target = num_frames;
    _calibration_sum = 0.0f;
    LOG_I("Starting calibration for %d frames", num_frames);
}

void I2SManager::resetStats() {
    _overrun_count = 0;
    _underrun_count = 0;
    _total_frames = 0;
}