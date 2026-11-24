"""
diagnostico.py - EXTRA A (no requerido por la práctica): diagnóstico del circuito analógico sin osciloscopio ni multímetro.

El ESP32 envía (si se activa) 1024 muestras crudas del ADC (64 ms) con su tabla de
calibración. Con eso el propio ADC funciona como VOLTÍMETRO (nivel de DC) y como
OSCILOSCOPIO (forma de onda, Vpp). diagnose() traduce las mediciones a un mensaje.
"""
from dataclasses import dataclass
import numpy as np

from actividad2_receptor.protocolo import FS, codes_to_volts

V_MID = 1.65                      # la salida del acondicionamiento debe estar en VCC/2


@dataclass
class Measurement:
    dc: float          # nivel de DC [V]
    vpp: float         # pico a pico robusto (percentiles 0.5-99.5) [V]
    vmin: float
    vmax: float
    level_dbfs: float  # nivel AC: 20log10(sqrt(2)*rms / 2048)
    hum_frac: float    # fracción de la energía AC en 50-70 Hz y armónicos (zumbido de la red)
    clip_frac: float   # fracción de muestras en los topes del ADC
    code_min: int
    code_max: int


def measure(codes: np.ndarray, cal_mv, fs: float = FS) -> Measurement:
    v = codes_to_volts(codes, cal_mv)
    c = codes.astype(np.float64)
    ac = c - c.mean()
    rms = float(np.sqrt(np.mean(ac ** 2)))
    lo, hi = np.percentile(v, [0.5, 99.5])
    # Zumbido de 60 Hz: energía en 50-70, 110-130 y 170-190 Hz respecto a la energía total AC
    X = np.abs(np.fft.rfft(ac * np.hanning(len(ac)))) ** 2
    f = np.fft.rfftfreq(len(ac), 1.0 / fs)
    hum_mask = ((f > 45) & (f < 75)) | ((f > 105) & (f < 135)) | ((f > 165) & (f < 195))
    tot = float(X[1:].sum())
    hum = float(X[hum_mask].sum()) / tot if tot > 0 else 0.0
    return Measurement(
        dc=float(v.mean()), vpp=float(hi - lo), vmin=float(v.min()), vmax=float(v.max()),
        level_dbfs=20.0 * np.log10(max(rms * np.sqrt(2.0) / 2048.0, 1e-6)),
        hum_frac=hum, clip_frac=float(np.mean((codes <= 5) | (codes >= 4090))),
        code_min=int(codes.min()), code_max=int(codes.max()))


def diagnose(m: Measurement):
    """Devuelve (nivel, mensaje) con nivel en {"ok", "warn", "error"}."""
    if m.code_max <= 20:
        return "error", ("GPIO34 lee 0 V. El cable está a GND o suelto, o la salida del op-amp está "
                         "pegada a 0 V (¿el op-amp recibe 3V3 y GND?).")
    if m.code_min >= 4075:
        return "error", ("GPIO34 lee el máximo (≥ 3.1 V). La salida está pegada a 3.3 V: op-amp saturado. "
                         "Revisa que su entrada + reciba 1.65 V del divisor Rbias1/Rbias2.")
    if m.dc < 0.6 or m.dc > 2.7:
        return "error", (f"DC = {m.dc:.2f} V; debería ser ≈ {V_MID:.2f} V. El op-amp está saturado o "
                         "mal polarizado: revisa el divisor 100k/100k en la entrada + y la alimentación.")
    if m.clip_frac > 0.005:
        return "warn", (f"Recorte: la señal toca los topes del ADC ({100 * m.clip_frac:.1f} % de muestras). "
                        "Baja la ganancia (Rf1 menor) o aleja el micrófono.")
    hum = m.hum_frac > 0.5 and m.vpp > 0.01
    if m.vpp < 0.015:
        return "warn", (f"DC correcto ({m.dc:.2f} V) pero casi no hay señal ({1000 * m.vpp:.0f} mVpp). "
                        "Aplaude cerca del micrófono: si el Vpp no sube, el micrófono no llega al op-amp "
                        "(revisa R_mic de 2.2 kΩ entre 3V3 y la cápsula, la polaridad del electret —la pata "
                        "unida a la carcasa va a GND—, C1 y Rg1). Si sube pero poco, la ganancia es baja: "
                        "cambia Rf1 de 100 kΩ a 470 kΩ–1 MΩ.")
    if hum:
        return "warn", (f"Hay señal ({1000 * m.vpp:.0f} mVpp) pero es sobre todo zumbido de 60 Hz. "
                        "Suele ser una entrada flotante o tierras separadas: une GND del circuito con GND "
                        "del ESP32 y acorta los cables.")
    return "ok", (f"Circuito OK: DC = {m.dc:.2f} V, señal = {1000 * m.vpp:.0f} mVpp "
                  f"({m.level_dbfs:.0f} dBFS). Habla o aplaude: el Vpp debe crecer.")


def trigger_window(codes: np.ndarray, n_show: int = 512) -> int:
    """Índice de inicio para una vista estable (flanco de subida cruzando la media)."""
    c = codes.astype(np.float64)
    mid = c.mean()
    lim = max(1, len(c) - n_show)
    idx = np.nonzero((c[:lim - 1] < mid) & (c[1:lim] >= mid))[0]
    return int(idx[0] + 1) if len(idx) else 0
