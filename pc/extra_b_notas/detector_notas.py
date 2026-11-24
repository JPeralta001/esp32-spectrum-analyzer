"""
detector_notas.py - EXTRA B: identificación de la nota musical a partir del espectro.

Entrada: los 1024 valores en dBFS que llegan del ESP32 (ya reconstruidos con la Ec. 11).
Se ejecuta en la PC, 20 veces por segundo (una vez por espectro recibido).

Algoritmo (se justifica con más detalle en el README, sección 5):
  1. PICOS: máximos locales por encima de un umbral (absoluto y relativo al ruido).
  2. PRECISIÓN MEJOR QUE Δf: interpolación parabólica con el bin del pico y sus 2 vecinos.
  3. FUNDAMENTAL: se prueban como candidatas f0 = pico/m (m = 1..4) y cada una recibe
       puntuación = Σ peso_h · amplitud del pico en h·f0     (lo que la candidata EXPLICA)
                    − λ · Σ amplitud de picos que NO son múltiplos de f0  (lo que NO explica)
     Así se resuelven los dos errores típicos:
       * "el pico más alto no es la fundamental" (2.ª armónica más fuerte): la candidata
         correcta suma más armónicas que la del armónico;
       * "fundamental ausente" (bocina pequeña que no reproduce graves): la candidata una
         octava arriba deja sin explicar las armónicas impares (3f0, 5f0...) y se penaliza.
  4. NOTA: f0 -> número MIDI -> nombre (Do5, La4...) y desviación en cents.
  5. ESTABILIDAD: votación sobre las últimas tramas (NoteTracker).
"""
from collections import Counter, deque
from dataclasses import dataclass
from typing import List, Optional, Tuple
import math
import numpy as np

from actividad2_receptor.protocolo import DF, N_BINS

NOTE_NAMES_ES = ["Do", "Do♯", "Re", "Re♯", "Mi", "Fa", "Fa♯", "Sol", "Sol♯", "La", "La♯", "Si"]
NOTE_NAMES_EN = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"]

HARM_WEIGHTS = [1.0, 0.8, 0.6, 0.5, 0.4, 0.3]   # peso de la armónica h = 1..6 (las bajas pesan más)
UNEXPLAINED_PENALTY = 0.7                        # λ: castigo por cada pico que la candidata no explica
HUM_MAX_HZ = 90.0                                # picos < 90 Hz (zumbido de 60 Hz) no se penalizan


def midi_to_names(midi: int) -> Tuple[str, str]:
    """MIDI 69 -> ("La4", "A4"). La octava cambia en Do: MIDI 72 = Do5."""
    octave = midi // 12 - 1
    return f"{NOTE_NAMES_ES[midi % 12]}{octave}", f"{NOTE_NAMES_EN[midi % 12]}{octave}"


def midi_to_freq(midi: float, a4: float = 440.0) -> float:
    """Afinación temperada: cada semitono multiplica la frecuencia por 2^(1/12)."""
    return a4 * 2.0 ** ((midi - 69.0) / 12.0)


@dataclass
class NoteResult:
    midi: int
    f0: float          # frecuencia fundamental estimada [Hz]
    cents: float       # desviación respecto a la nota temperada más cercana (100 cents = 1 semitono)
    level_db: float    # nivel del pico de la fundamental [dBFS]
    name_es: str
    name_en: str


class NoteDetector:
    def __init__(self, a4=440.0, thr_db=-65.0, margin_db=18.0,
                 fmin=63.5, fmax=2100.0, max_peaks=8):
        self.a4, self.thr_db, self.margin_db = a4, thr_db, margin_db
        self.fmin, self.fmax, self.max_peaks = fmin, fmax, max_peaks
        self.df = DF                     # Δf = fs/N; cambia si la GUI cambia fs (Nyquist)

    # ---- PASOS 1-2: picos con precisión sub-bin ------------------------------
    def find_peaks(self, db: np.ndarray) -> List[Tuple[float, float]]:
        """Devuelve [(frecuencia_Hz, nivel_dB)] de los picos, del más fuerte al más débil."""
        # Umbral adaptativo: el mayor entre el umbral de la GUI y (ruido de fondo + 18 dB).
        # La mediana del espectro estima el piso de ruido (la mayoría de los bins son ruido).
        floor = float(np.median(db[3:700]))
        thr = max(self.thr_db, floor + self.margin_db)
        # Máximo local: mayor que sus 2 vecinos de cada lado (el lóbulo de Hann mide ±2 bins)
        idx = np.arange(3, N_BINS - 3)
        c = db[idx]
        is_pk = ((c > db[idx - 1]) & (c >= db[idx + 1]) &
                 (c > db[idx - 2]) & (c >= db[idx + 2]) & (c > thr))
        peaks = []
        for k in idx[is_pk]:
            # Interpolación parabólica: se ajusta una parábola a los dB de los bins k-1, k, k+1
            # y se toma su vértice. δ ∈ [-0.5, 0.5] es la corrección en fracciones de bin:
            #     δ = ½ (a − c) / (a − 2b + c),   f = (k + δ)·Δf
            # Con Hann el error queda en pocos cents (1 bin = 7.8 Hz ≈ 26 cents en Do5).
            a, b, cc = float(db[k - 1]), float(db[k]), float(db[k + 1])
            den = a - 2.0 * b + cc
            p = 0.0 if den > -1e-6 else max(-0.5, min(0.5, 0.5 * (a - cc) / den))
            peaks.append(((k + p) * self.df, b - 0.25 * (a - cc) * p))   # (frecuencia, nivel en el vértice)
        peaks.sort(key=lambda t: -t[1])
        return peaks[: self.max_peaks]

    # ---- PASO 3: fundamental por suma armónica con penalización ------------
    def estimate_f0(self, peaks: List[Tuple[float, float]]) -> Optional[Tuple[float, float]]:
        if not peaks:
            return None
        amax = 10.0 ** (peaks[0][1] / 20.0)
        amps = [(f, 10.0 ** (l / 20.0) / amax, l) for f, l in peaks]   # amplitudes relativas (0..1]

        # Candidatas: cada uno de los 5 picos más fuertes podría ser la armónica 1, 2, 3 o 4
        cands = set()
        for f, _, _ in amps[:5]:
            for m in (1, 2, 3, 4):
                f0 = f / m
                if self.fmin <= f0 <= self.fmax:
                    cands.add(round(f0, 3))

        best, best_score, best_level = None, -1e9, -120.0
        for f0 in cands:
            score, matched, has_fund, level = 0.0, 0, False, -120.0
            explained = set()
            for h, w in enumerate(HARM_WEIGHTS, start=1):
                fh = f0 * h
                tol = 12.0 + 0.005 * fh                 # ±12 Hz (más un poco en alta frecuencia)
                j_best, a_best, l_best = -1, 0.0, -120.0
                for j, (f, a, l) in enumerate(amps):
                    if abs(f - fh) <= tol and a > a_best:
                        j_best, a_best, l_best = j, a, l
                if j_best >= 0:
                    explained.add(j_best)
                    matched += 1
                    score += w * a_best                 # lo que la candidata SÍ explica
                    if h == 1:
                        has_fund, level = True, l_best
            if not has_fund and matched < 2:            # un solo armónico no basta para inferir f0
                continue
            # Penalización: picos por encima de la candidata que no son múltiplos suyos.
            # Ej.: notas con fundamental ausente (220 Hz) dan picos en 440, 660, 880, 1100.
            # La candidata 440 explica 440 y 880 pero deja 660 y 1100 sin explicar.
            unexplained = sum(a for j, (f, a, _) in enumerate(amps)
                              if j not in explained and f > max(HUM_MAX_HZ, 0.9 * f0)
                              and f < 6.5 * f0)
            score -= UNEXPLAINED_PENALTY * unexplained
            if score > best_score:
                best, best_score = f0, score
                best_level = level if has_fund else peaks[0][1]
        return (best, best_level) if best else None

    # ---- PASO 4: frecuencia -> nota temperada --------------------------------
    def detect(self, db: np.ndarray) -> Optional[NoteResult]:
        est = self.estimate_f0(self.find_peaks(db))
        if est is None:
            return None
        f0, level = est
        midi_f = 69.0 + 12.0 * math.log2(f0 / self.a4)   # 69 = La4; 12 semitonos por octava
        midi = int(round(midi_f))
        es, en = midi_to_names(midi)
        return NoteResult(midi, f0, 100.0 * (midi_f - midi), level, es, en)


class NoteTracker:
    """PASO 5: voto mayoritario sobre las últimas `window` tramas (20 tramas/s).

    Con window=7 y need=4 la nota se publica cuando aparece en 4 de las últimas 7
    tramas: ~0.2 s de respuesta (el requisito es < 1 s) y se evitan parpadeos.
    """

    def __init__(self, window=7, need=4):
        self.hist = deque(maxlen=window)
        self.need = need

    def reset(self):
        self.hist.clear()

    def update(self, res: Optional[NoteResult]) -> Optional[NoteResult]:
        self.hist.append(res)
        notes = [r.midi for r in self.hist if r is not None]
        if not notes:
            return None
        midi, count = Counter(notes).most_common(1)[0]
        if count < self.need:
            return None
        sel = [r for r in self.hist if r is not None and r.midi == midi]
        last = sel[-1]
        f0 = float(np.mean([r.f0 for r in sel]))
        cents = float(np.mean([r.cents for r in sel]))
        return NoteResult(midi, f0, cents, float(np.mean([r.level_db for r in sel])),
                          last.name_es, last.name_en)
