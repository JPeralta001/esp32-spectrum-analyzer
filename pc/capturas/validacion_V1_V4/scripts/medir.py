"""Mide V1-V4 con el ESP32 y guarda los datos crudos (npz + csv) de cada caso."""
import os, sys, csv, time, json
import numpy as np
from esp import ESP, summarize, SRC_ADC, SRC_PC, salida_audio, REPO
from pruebas_sin_hardware.fuentes_audio import ToneSource, WavSource

OUT = os.path.join(REPO, "capturas", "validacion_V1_V4", "datos")
os.makedirs(OUT, exist_ok=True)
AUD = os.path.join(REPO, "pruebas_sin_hardware", "audios")
SECS = 3.0

e = ESP()


def save(name, desc, fr, sc):
    db, m, lev = summarize(fr, sc)
    np.savez_compressed(os.path.join(OUT, name + ".npz"), frames_db=db.astype(np.float32), mean_db=m,
                        seq=np.array([f[1] for f in fr]),
                        scope=np.array([x[1] for x in sc]) if sc else np.zeros((0, 1024)),
                        cal=np.array(sc[-1][2]) if sc else np.zeros(5), desc=desc)
    with open(os.path.join(OUT, name + "_espectro.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["k", "f_Hz", "dBFS_promedio", "dBFS_ultima_trama"])
        for k in range(1024):
            w.writerow([k, f"{k * 7.8125:.4f}", f"{m[k]:.3f}", f"{db[-1][k]:.3f}"])
    k = int(np.argmax(m[1:])) + 1
    lv = np.median([l.level_dbfs for l in lev]) if lev else float("nan")
    seqs = [f[1] for f in fr]
    lost = sum(((b - a) & 0xFFFF) - 1 for a, b in zip(seqs, seqs[1:]))
    print(f"{name:28s} frames={len(fr):3d} perdidas={lost} pico k={k:4d} ({k * 7.8125:7.1f} Hz) {m[k]:6.1f} dBFS"
          f" | osc {lv:6.1f} dBFS", flush=True)


def adc_case(name, desc, play):
    play()
    fr, sc = e.collect(SECS, settle=1.5)
    salida_audio.detener()
    save(name, desc, fr, sc)
    time.sleep(0.4)


def pc_case(name, desc, src):
    src.fs = 16000
    e.inj_src = src
    fr, sc = e.collect(SECS, settle=1.0)
    e.inj_src = None
    save(name, desc, fr, sc)
    time.sleep(0.3)


tone = lambda w, f, a: (lambda: salida_audio.reproducir_tono(w, f, a))

# ---------------- ADC real: bocina de la PC -> micrófono -> preamp -> Sallen-Key -> GPIO34 -------------
e.setup(SRC_ADC, scope=True)
time.sleep(1.0)
adc_case("ADC_silencio", "ADC, sin señal (piso de ruido)", lambda: None)
for a in (0, -6, -12, -24, -40):
    adc_case(f"ADC_V1_1000Hz_{a}dB", f"ADC, bocina: seno 1000 Hz, {a} dB en la salida de audio", tone("Sinusoide", 1000, a))
adc_case("ADC_V2_1003.9Hz_0dB", "ADC, bocina: seno 1003.9 Hz, 0 dB", tone("Sinusoide", 1003.90625, 0))
adc_case("ADC_V1_1000Hz_0dB_rep", "ADC, bocina: seno 1000 Hz, 0 dB (repetición tras V2)", tone("Sinusoide", 1000, 0))
adc_case("ADC_V3_cuadrada_500Hz", "ADC, bocina: cuadrada 500 Hz (armónicos hasta 20 kHz), 0 dB", tone("Cuadrada", 500, 0))
for f in (7000, 9000, 12000):
    adc_case(f"ADC_V4_{f // 1000}kHz", f"ADC, bocina: seno {f} Hz, 0 dB (pasa por el Sallen-Key)", tone("Sinusoide", f, 0))

# ---------------- Referencia: audio inyectado por USB (sin ADC, solo procesamiento) ----------------------
e.setup(SRC_PC, scope=True)
time.sleep(1.0)
for a in (0, -12, -40):
    pc_case(f"USB_V1_1000Hz_{a}dBFS", f"USB (sin ADC): V1_seno_1000Hz_{a}dBFS.wav",
            WavSource(os.path.join(AUD, f"V1_seno_1000Hz_{a}dBFS.wav"), loop=True))
pc_case("USB_V2_1003.9Hz_0dBFS", "USB (sin ADC): V2_seno_1003.9Hz_0dBFS.wav",
        WavSource(os.path.join(AUD, "V2_seno_1003.9Hz_0dBFS.wav"), loop=True))
pc_case("USB_V3_cuadrada_500Hz", "USB (sin ADC): V3_cuadrada_500Hz.wav",
        WavSource(os.path.join(AUD, "V3_cuadrada_500Hz.wav"), loop=True))
for f in (7, 9, 12):
    pc_case(f"USB_V4_{f}kHz", f"USB (sin ADC): V4_alias_{f}kHz_fs48k.wav, muestreo puntual a 16 kHz",
            WavSource(os.path.join(AUD, f"V4_alias_{f}kHz_fs48k.wav"), loop=True))

# volver al modo normal (ADC) y cerrar
e.setup(SRC_ADC, scope=False)
time.sleep(0.5)
print("stats ESP32:", e.stats)
e.close()
