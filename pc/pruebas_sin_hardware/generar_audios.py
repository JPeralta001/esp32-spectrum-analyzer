"""
generar_audios.py - Genera los audios de prueba en audios/ (PCM 16 bits, mono).

Uso:  py generar_audios.py

Cada archivo está pensado para una validación de la práctica (V1-V5) o para el Extra B.
Se usan desde la GUI de dos formas: reproducidos por la salida de audio de la PC hacia el
ADC (fuente «ADC del ESP32» + casilla 🔈), o enviados por USB sin pasar por el ADC
(fuente «Audio inyectado por USB»).
"""
import os
import sys
import wave
import numpy as np

# Consolas de Windows con página de códigos distinta de UTF-8 (p. ej. cp932/cp1252)
# no pueden imprimir acentos: se fuerza UTF-8 en la salida.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "audios")
FS = 16000


def save(name, x, rate=FS):
    os.makedirs(OUT, exist_ok=True)
    x = np.clip(x, -1.0, 1.0)
    pcm = np.rint(x * 32767).astype("<i2")
    with wave.open(os.path.join(OUT, name), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm.tobytes())
    print(f"  {name:48s} {len(x) / rate:6.1f} s  @ {rate} Hz")


def db(a):
    return 10.0 ** (a / 20.0)


def sine(f, dur, amp, rate=FS):
    t = np.arange(int(dur * rate)) / rate
    return amp * np.sin(2 * np.pi * f * t)


def midi_f(m):
    return 440.0 * 2.0 ** ((m - 69) / 12.0)


def note(f, dur, harms, decay=0.9, level=0.45, rng=None):
    """Tono con armónicos (amplitudes relativas `harms`) y envolvente de ataque/decaimiento."""
    t = np.arange(int(dur * FS)) / FS
    x = np.zeros_like(t)
    for h, a in enumerate(harms, start=1):
        if f * h < 7800:
            x += a * np.sin(2 * np.pi * f * h * t + (rng.uniform(0, 2 * np.pi) if rng else 0))
    env = np.minimum(1.0, t / 0.01) * np.exp(-t / decay)
    x *= env
    return level * x / max(1e-9, np.max(np.abs(x)))


def sequence(freqs, harms, dur=1.5, gap=0.4, noise_db=None, seed=0, decay=0.9):
    rng = np.random.default_rng(seed)
    parts = [np.zeros(int(0.5 * FS))]
    for f in freqs:
        parts.append(note(f, dur, harms, decay=decay, rng=rng))
        parts.append(np.zeros(int(gap * FS)))
    x = np.concatenate(parts)
    if noise_db is not None:
        x = x + rng.standard_normal(len(x)) * db(noise_db)
    return x


def main():
    print("Generando audios de prueba en", OUT)

    # --- V1: tono centrado en un bin (k = 128). Niveles de la Tabla 2 ---
    for lvl in (0, -12, -40):
        save(f"V1_seno_1000Hz_{lvl}dBFS.wav", sine(1000.0, 6.0, db(lvl) * 0.99997))
    # --- V2: tono entre dos bins (k = 128.5), mismo nivel que V1 a 0 dBFS ---
    save("V2_seno_1003.9Hz_0dBFS.wav", sine(1003.9, 6.0, 0.99997))

    # --- V3: onda cuadrada de 500 Hz limitada en banda (armónicos impares < fs/2) ---
    t = np.arange(6 * FS) / FS
    sq = np.zeros_like(t)
    for k in range(1, 16, 2):                       # 500, 1500, ..., 7500 Hz
        sq += (4.0 / (np.pi * k)) * np.sin(2 * np.pi * 500.0 * k * t)
    save("V3_cuadrada_500Hz.wav", 0.75 * sq)

    # --- V4: aliasing. Se generan a 48 kHz; la GUI toma 1 de cada 3 muestras (sin filtro) ---
    for f in (7000, 9000, 12000):
        save(f"V4_alias_{f // 1000}kHz_fs48k.wav", sine(float(f), 6.0, db(-6), rate=48000), rate=48000)

    # --- V5: ruido blanco (piso de ruido plano) ---
    rng = np.random.default_rng(5)
    save("V5_ruido_blanco.wav", np.clip(rng.standard_normal(6 * FS) * 0.15, -1, 1))

    # --- Nyquist (demostración): barrido lineal de 100 Hz a 20 kHz en 20 s, a 48 kHz ---
    # Con cualquier fs de la GUI, el pico sube hasta fs/2, "rebota" y baja (aliasing).
    r, dur = 48000, 20.0
    t = np.arange(int(dur * r)) / r
    f0, f1 = 100.0, 20000.0
    fase = 2 * np.pi * (f0 * t + (f1 - f0) * t ** 2 / (2 * dur))      # f(t) = f0 + (f1-f0)·t/dur
    save("NYQUIST_barrido_100Hz_20kHz_fs48k.wav", 0.5 * np.sin(fase), rate=r)

    # --- Nyquist (demostración): tono de 1000 Hz con fs = 2 kHz, justo en fs/2 ---
    # Con 2 muestras por ciclo lo que se mide depende de la FASE del tono:
    #   seno     -> las muestras caen en los cruces por cero: todas valen 0 (desaparece)
    #   coseno   -> caen en los picos (+A, -A, +A...): se ve el tono completo
    #   fase 45° -> caen en ±A·sin(45°) = ±0.707·A: se ve 3 dB más bajo
    # Duración múltiplo exacto del periodo (16 muestras a 16 kHz): el bucle no rompe la fase.
    t = np.arange(6 * FS) / FS
    amp = db(-6)
    save("NYQUIST_seno_1000Hz_-6dBFS.wav", amp * np.sin(2 * np.pi * 1000 * t))
    save("NYQUIST_coseno_1000Hz_-6dBFS.wav", amp * np.cos(2 * np.pi * 1000 * t))
    save("NYQUIST_fase45_1000Hz_-6dBFS.wav", amp * np.sin(2 * np.pi * 1000 * t + np.pi / 4))

    # --- Extra B: notas de la octava 5 ---
    octava5 = [72 + i for i in range(12)]             # Do5 ... Si5
    harm_piano = [1.0, 0.5, 0.3, 0.15, 0.08]
    harm_dificil = [0.55, 1.0, 0.35, 0.12, 0.05]      # 2a armónica MAYOR que la fundamental
    harm_pura = [1.0, 0.05]
    order = np.random.default_rng(2026).permutation(octava5)
    save("NOTAS_octava5_aleatorio_piano.wav",
         sequence([midi_f(m) for m in order], harm_piano, noise_db=-60, seed=1))
    save("NOTAS_octava5_aleatorio_armonico2_fuerte.wav",
         sequence([midi_f(m) for m in np.random.default_rng(7).permutation(octava5)],
                  harm_dificil, noise_db=-55, seed=2))
    save("NOTAS_octava5_ascendente_pura.wav",
         sequence([midi_f(m) for m in octava5], harm_pura, dur=1.2, seed=3))

    # --- Piano completo C2..C6: se ilumina todo el teclado ---
    save("NOTAS_barrido_C2_C6.wav",
         sequence([midi_f(m) for m in range(36, 85)], harm_piano, dur=0.7, gap=0.15, seed=4, decay=0.6))

    # --- Afinación: La4 desafinado (0, +15, -25, +40 cents) -> colores del piano ---
    cents = [0, 15, -25, 40, -8]
    save("AFINACION_La4_desafinado.wav",
         sequence([440.0 * 2 ** (c / 1200.0) for c in cents], harm_piano, dur=2.0, seed=6))
    print("Listo.")


if __name__ == "__main__":
    main()
