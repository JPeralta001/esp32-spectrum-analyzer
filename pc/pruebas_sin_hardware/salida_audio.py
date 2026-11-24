"""
salida_audio.py - La salida de audio de la PC como GENERADOR DE FUNCIONES (V1–V4 con el ADC real).

El PDF permite, a falta de generador, usar otro dispositivo que genere la señal de prueba.
La tarjeta de sonido de la PC lo hace: reproduce un seno/cuadrada/WAV por la salida de
audífonos y esa señal ANALÓGICA entra al ADC del ESP32. A diferencia del modo «Audio desde
la PC», aquí sí se valida el muestreo real (ADC + DMA a 16 kHz), incluido el aliasing de V4.

La tarjeta de sonido trabaja a 48 kHz, así que puede generar 7, 9 y 12 kHz de verdad.
Solo usa la biblioteca estándar (winsound), sin dependencias extra. Solo Windows.
"""
import os
import tempfile
import wave

import numpy as np

try:
    import winsound
except ImportError:          # no es Windows
    winsound = None

RATE = 48000                 # frecuencia de la tarjeta de sonido
_TMP = os.path.join(tempfile.gettempdir(), "practica2_generador.wav")


def disponible() -> bool:
    return winsound is not None


def _bandlimited(waveform: str, f: float, t: np.ndarray) -> np.ndarray:
    """Formas de onda con armónicos solo hasta 20 kHz (sin aliasing dentro de la tarjeta de sonido)."""
    nmax = int(20000 // f) if f > 0 else 1
    if waveform == "Cuadrada":             # armónicos impares 1/k
        return (4 / np.pi) * sum(np.sin(2 * np.pi * k * f * t) / k for k in range(1, nmax + 1, 2))
    if waveform == "Triangular":           # armónicos impares 1/k², signo alternado
        return (8 / np.pi ** 2) * sum(((-1) ** ((k - 1) // 2)) * np.sin(2 * np.pi * k * f * t) / k ** 2
                                      for k in range(1, nmax + 1, 2))
    if waveform == "Diente de sierra":     # todos los armónicos 1/k
        return (2 / np.pi) * sum(((-1) ** (k + 1)) * np.sin(2 * np.pi * k * f * t) / k for k in range(1, nmax + 1))
    return np.sin(2 * np.pi * f * t)


def reproducir_tono(waveform: str, freq: float, amp_db: float, segundos: float = 10.0):
    """Sintetiza la señal a 48 kHz y la reproduce en bucle por la salida de audio."""
    if not disponible():
        return
    n = int(RATE * segundos)
    t = np.arange(n) / RATE
    if waveform == "Ruido blanco":
        x = np.random.default_rng(0).standard_normal(n) / 3.0
    else:
        x = _bandlimited(waveform, freq, t)
        x = x / max(1e-9, np.max(np.abs(x)))
    x = np.clip(x * 10 ** (amp_db / 20.0), -1, 1)
    with wave.open(_TMP, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes((x * 32767).astype("<i2").tobytes())
    reproducir_wav(_TMP)


def reproducir_wav(path: str):
    """Reproduce un WAV en bucle (asíncrono) por la salida de audio predeterminada."""
    if disponible():
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)


def detener():
    if disponible():
        winsound.PlaySound(None, 0)
