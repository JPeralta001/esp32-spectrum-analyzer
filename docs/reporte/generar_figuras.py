#!/usr/bin/env python3
"""
generar_figuras.py - Figuras del reporte (PDF vectorial, ejes y unidades) para Overleaf.

Uso:
  py generar_figuras.py
      Genera las figuras que salen de datos REALES ya grabados con la placa
      (tests/datos_reales/): espectro de una nota y línea de tiempo de la octava 5.

  py generar_figuras.py ../../pc/capturas/captura_XXXX_espectro.csv  v1_1000Hz  [fmax_Hz]  [f_marcar_Hz ...]
      Convierte una captura de la GUI (botón 📷) en figuras/v1_1000Hz.pdf.
      Ejemplos:
        py generar_figuras.py ..\\..\\pc\\capturas\\captura_20261125_101500_espectro.csv v1_1000Hz 2000 1000
        py generar_figuras.py ...csv v3_cuadrada 8000 500 1500 2500 3500 4500
        py generar_figuras.py ...csv v4_9kHz 8000 7000

Las figuras quedan en figuras/; súbelas a Overleaf junto con reporte.tex.
"""
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
OUT = os.path.join(HERE, "figuras")
sys.path.insert(0, os.path.join(ROOT, "pc"))

FS, N = 16000, 2048
DF = FS / N

plt.rcParams.update({
    "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8, "legend.fontsize": 7,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "figure.dpi": 150,
    "axes.grid": True, "grid.alpha": 0.3, "pdf.fonttype": 42,
})
COL = (3.4, 2.1)          # ancho de UNA columna del formato IEEE (pulgadas)


def guardar(fig, nombre):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, nombre + ".pdf")
    fig.tight_layout(pad=0.3)
    fig.savefig(path)
    plt.close(fig)
    print("  ->", os.path.relpath(path, HERE))


def espectro(f, db, nombre, fmax=FS / 2, marcar=(), titulo=None):
    fig, ax = plt.subplots(figsize=COL)
    ax.plot(f, db, lw=0.8, color="#1f5fa8")
    for fm in marcar:
        k = int(round(fm / DF))
        ax.axvline(fm, color="#c0392b", lw=0.6, ls="--")
        ax.annotate(f"{fm:g} Hz\n{db[k]:.1f} dB", (fm, db[k]), textcoords="offset points",
                    xytext=(4, -2), fontsize=6, color="#c0392b", va="top")
    ax.set_xlim(0, fmax)
    ax.set_ylim(-120, 0)
    ax.set_xlabel("Frecuencia (Hz)")
    ax.set_ylabel("Magnitud (dBFS)")
    if titulo:
        ax.set_title(titulo)
    guardar(fig, nombre)


def desde_csv(csv, nombre, fmax, marcar):
    d = np.genfromtxt(csv, delimiter=",", names=True, encoding="utf-8-sig")
    espectro(d["f_Hz"], d["dBFS"], nombre, fmax, marcar)


def figuras_reales():
    from actividad2_receptor.protocolo import dequantize
    from extra_b_notas.detector_notas import NoteDetector, NoteTracker, midi_to_names

    d = np.load(os.path.join(ROOT, "tests", "datos_reales", "mic_octava5_aleatorio.npz"))
    T, Q = d["t"], d["q"]
    det, trk = NoteDetector(), NoteTracker()
    res = [trk.update(det.detect(dequantize(q))) for q in Q]

    # 1) Espectro real de una nota (la trama más fuerte de la primera nota)
    sel = np.nonzero((T > 0.6) & (T < 2.0))[0]
    lv = [np.sum(10 ** (dequantize(Q[i])[2:] / 10)) for i in sel]
    i = sel[int(np.argmax(lv))]
    db = dequantize(Q[i])
    pk = det.find_peaks(db)[:4]
    r = det.detect(db)
    f = np.arange(N // 2) * DF
    espectro(f, db, "espectro_nota_real", 4000, marcar=[round(p[0], 1) for p in pk[:3]])
    if r:
        print(f"     (nota detectada: {r.name_es}, f0 = {r.f0:.1f} Hz, {r.cents:+.0f} cents)")

    # 2) Línea de tiempo: nota esperada vs detectada (octava 5 en orden aleatorio)
    order = [int(m) for m in np.random.default_rng(2026).permutation([72 + k for k in range(12)])]
    fig, ax = plt.subplots(figsize=(3.4, 2.3))
    for j, m in enumerate(order):
        t0 = 0.5 + j * 1.9
        ax.plot([t0, t0 + 1.5], [m, m], color="#bbbbbb", lw=4, solid_capstyle="butt")
    tt = [t for t, x in zip(T, res) if x is not None]
    mm = [x.midi for x in res if x is not None]
    ax.plot(tt, mm, ".", ms=2.5, color="#1f5fa8", label="detectada")
    ax.plot([], [], color="#bbbbbb", lw=4, label="reproducida")
    ax.set_yticks(range(72, 84))
    ax.set_yticklabels([midi_to_names(m)[0] for m in range(72, 84)])
    ax.set_xlabel("Tiempo (s)")
    ax.set_ylabel("Nota")
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False)
    guardar(fig, "notas_octava5_real")


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        fmax = float(sys.argv[3]) if len(sys.argv) > 3 else FS / 2
        marcar = [float(x) for x in sys.argv[4:]]
        desde_csv(sys.argv[1], sys.argv[2], fmax, marcar)
    else:
        print("Figuras con datos reales de la placa:")
        figuras_reales()
