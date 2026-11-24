"""
fuentes_audio.py - EXTRA (no requerido): audio de prueba que la GUI "inyecta" al ESP32
en lugar del micrófono, o reproduce por la salida de audio de la PC.

Las fuentes entregan muestras a fs = 16 kHz en el rango [-1, 1]; to_adc_codes() las
convierte a códigos de 12 bits (0..4095) con 2048 como cero, igual que vería el ADC
con la señal montada sobre VCC/2. El ESP32 ejecuta sobre ellas EXACTAMENTE la misma
cadena que con el micrófono (quitar DC, Hann, FFT, dBFS, 8 bits, protocolo).

WavSource remuestrea a 16 kHz por MUESTREO PUNTUAL (sin filtro antialiasing), igual
que un ADC sin filtro: un WAV de 48 kHz con un tono de 9 kHz aparecerá en 7 kHz.
"""
import wave
import numpy as np

FS = 16000


def to_adc_codes(x: np.ndarray) -> np.ndarray:
    """Float [-1, 1] -> códigos de ADC de 12 bits (A_FS = 2048 cuentas, DC = 2048)."""
    return np.clip(np.rint(2048.0 + 2048.0 * x), 0, 4095).astype(np.uint16)


class AudioSource:
    fs = FS                       # frecuencia a la que se entregan las muestras
    name = "silencio"
    finished = False

    def read(self, n: int) -> np.ndarray:
        return np.zeros(n)

    def reset(self):
        pass


class WavSource(AudioSource):
    def __init__(self, path: str, loop: bool = False):
        with wave.open(path, "rb") as wf:
            ch, sw, self.rate, nframes = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
            raw = wf.readframes(nframes)
        if sw == 2:
            x = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        elif sw == 1:
            x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
        elif sw == 3:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            v = np.where(v >= 1 << 23, v - (1 << 24), v)
            x = v.astype(np.float64) / (1 << 23)
        elif sw == 4:
            x = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
        else:
            raise ValueError(f"WAV de {8 * sw} bits no soportado (use PCM de 8/16/24/32 bits)")
        if ch > 1:
            x = x.reshape(-1, ch).mean(axis=1)
        self.x = x
        self.loop = loop
        self.name = path.replace("\\", "/").split("/")[-1]
        self.pos = 0.0
        self.finished = False

    @property
    def step(self) -> float:
        # Muestras del archivo por cada muestra entregada (sin filtro: como un ADC sin antialiasing)
        return self.rate / self.fs

    @property
    def duration(self) -> float:
        return len(self.x) / self.rate

    def reset(self):
        self.pos = 0.0
        self.finished = False

    def read(self, n: int) -> np.ndarray:
        if len(self.x) == 0:
            return np.zeros(n)
        idx = np.floor(self.pos + np.arange(n) * self.step).astype(np.int64)
        if self.loop:
            out = self.x[idx % len(self.x)]
            self.pos = (self.pos + n * self.step) % len(self.x)
            return out
        valid = idx < len(self.x)
        out = np.zeros(n)
        out[valid] = self.x[idx[valid]]
        self.pos += n * self.step
        if not valid.all() or self.pos >= len(self.x):
            self.finished = True
        return out


class ToneSource(AudioSource):
    """Generador de funciones digital a fs = 16 kHz (frecuencias > 8 kHz se aliasan)."""
    WAVEFORMS = ("Sinusoide", "Cuadrada", "Triangular", "Diente de sierra", "Ruido blanco")

    def __init__(self, waveform="Sinusoide", freq=1000.0, amp_db=-6.0):
        self.waveform, self.freq, self.amp_db = waveform, float(freq), float(amp_db)
        self.phase = 0.0
        self.rng = np.random.default_rng(1234)
        self.name = "Generador"

    def read(self, n: int) -> np.ndarray:
        amp = 10.0 ** (self.amp_db / 20.0)
        if self.waveform == "Ruido blanco":
            return np.clip(self.rng.standard_normal(n) * amp / 3.0, -1, 1)
        inc = self.freq / self.fs
        ph = (self.phase + inc * np.arange(n)) % 1.0
        self.phase = (self.phase + inc * n) % 1.0
        if self.waveform == "Cuadrada":
            x = np.where(ph < 0.5, 1.0, -1.0)
        elif self.waveform == "Triangular":
            x = 4.0 * np.abs(ph - 0.5) - 1.0
        elif self.waveform == "Diente de sierra":
            x = 2.0 * ph - 1.0
        else:
            x = np.sin(2.0 * np.pi * ph)
        return x * amp
