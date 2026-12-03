"""Extra A: barrido de frecuencia por la bocina -> micrófono -> preamp -> Sallen-Key -> ADC.

Cada tono cae justo en un bin (f = k·Δf). El nivel se toma como la potencia de los bins k-1..k+1
dividida entre 1.5 (energía de un tono centrado con Hann), promediada en 2.5 s.
Resultado: datos/barrido_respuesta.csv
"""
import os, csv, time
import numpy as np
from esp import ESP, summarize, SRC_ADC, salida_audio, REPO

OUT = os.path.join(REPO, "capturas", "validacion_V1_V4", "datos")
DF = 7.8125
KS = [13, 19, 26, 38, 51, 64, 77, 90, 102, 128, 154, 179, 192, 205, 230, 256, 282, 307, 333, 358, 384,
      410, 448, 512, 576, 640, 704, 768, 832, 896, 960, 1000]

e = ESP()
e.setup(SRC_ADC, scope=False)
time.sleep(1.0)
fr, _ = e.collect(2.5, settle=0.5)
floor = summarize(fr, [])[1]
rows = []
for k in KS:
    f = k * DF
    salida_audio.reproducir_tono("Sinusoide", f, 0)
    fr, _ = e.collect(2.5, settle=1.2)
    salida_audio.detener()
    m = summarize(fr, [])[1]
    p = 10 * np.log10(np.sum(10 ** (m[k - 1:k + 2] / 10)) / 1.5)
    pf = 10 * np.log10(np.sum(10 ** (floor[k - 1:k + 2] / 10)) / 1.5)
    rows.append((k, f, p, pf))
    print(f"k={k:4d} f={f:7.1f} Hz  nivel={p:6.1f} dBFS  piso={pf:6.1f}", flush=True)
    time.sleep(0.3)
e.close()
with open(os.path.join(OUT, "barrido_respuesta.csv"), "w", newline="", encoding="utf-8-sig") as fh:
    w = csv.writer(fh)
    w.writerow(["k", "f_Hz", "nivel_dBFS", "piso_dBFS"])
    for r in rows:
        w.writerow([r[0], f"{r[1]:.4f}", f"{r[2]:.2f}", f"{r[3]:.2f}"])
