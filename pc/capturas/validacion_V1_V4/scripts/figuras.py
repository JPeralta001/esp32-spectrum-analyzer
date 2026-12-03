"""Figuras de V1-V4 para el reporte (PNG 200 dpi + PDF) a partir de los npz medidos."""
import os
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from esp import REPO, codes_to_volts

BASE = os.path.join(REPO, "capturas", "validacion_V1_V4")
D = os.path.join(BASE, "datos")
F = os.path.join(BASE, "figuras")
os.makedirs(F, exist_ok=True)
DF = 7.8125
f = np.arange(1024) * DF
L = lambda n: np.load(os.path.join(D, n + ".npz"))
M = lambda n: L(n)["mean_db"]

plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.3, "figure.dpi": 100,
                     "axes.spines.top": False, "axes.spines.right": False, "savefig.bbox": "tight"})
BLUE, ORANGE, GRAY, RED, GREEN = "#1f77b4", "#e67e22", "#8a8a8a", "#c0392b", "#2e8b57"


def save(fig, name):
    fig.savefig(os.path.join(F, name + ".png"), dpi=200)
    fig.savefig(os.path.join(F, name + ".pdf"))
    plt.close(fig)
    print("ok", name)


def spec_axes(ax, xmax=8000, title=None):
    ax.set_xlim(0, xmax); ax.set_ylim(-120, 0)
    ax.set_xlabel("Frecuencia (Hz)"); ax.set_ylabel("Magnitud (dBFS)")
    if title: ax.set_title(title, fontsize=9)


def stems(ax, n, k0, k1, color, label, dx=0.0):
    k = np.arange(k0, k1 + 1); y = M(n)[k]
    ax.vlines(f[k] + dx, -120, y, color=color, lw=2.2)
    ax.plot(f[k] + dx, y, "o", color=color, ms=4, label=label)
    return y


# ---------------------------------------------------------------- V1 ----
lv = [0, -6, -12, -24, -40]
cols = plt.cm.viridis(np.linspace(0, 0.85, len(lv)))
fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 2.9), gridspec_kw={"width_ratios": [1.5, 1]})
a.plot(f, M("ADC_silencio"), color=GRAY, lw=0.7, label="Sin señal (piso)")
a.plot(f, M("ADC_V1_1000Hz_0dB"), color=BLUE, lw=0.9, label="Seno 1000 Hz")
spec_axes(a, title="(a) Espectro completo, nivel 0 dB")
a.annotate("k = 128\n1000.0 Hz\n−29.6 dBFS", (1000, -29.6), (2300, -22), fontsize=8,
           arrowprops=dict(arrowstyle="->", lw=0.7))
a.legend(fontsize=7, loc="upper right")
for c, l in zip(cols, lv):
    b.plot(f, M(f"ADC_V1_1000Hz_{l}dB"), "-o", color=c, lw=1, ms=2.5, label=f"{l} dB")
spec_axes(b, title="(b) Zoom: cinco niveles en la salida de audio")
b.set_xlim(960, 1040); b.set_ylim(-100, -20)
b.legend(fontsize=7, ncol=2, loc="upper right", title="Nivel aplicado", title_fontsize=7)
fig.suptitle("V1 con el ADC del ESP32 (bocina → micrófono → GPIO34): seno de 1000 Hz", fontsize=9.5)
fig.tight_layout(); save(fig, "V1_ADC_1000Hz")

# V1 linealidad: pico vs nivel aplicado
pk = np.array([M(f"ADC_V1_1000Hz_{l}dB")[128] for l in lv])
osc = []
for l in lv:
    z = L(f"ADC_V1_1000Hz_{l}dB")
    osc.append(None)
fig, ax = plt.subplots(figsize=(3.5, 2.8))
x = np.array(lv)
ax.plot(x, x + pk[0], "--", color=GRAY, lw=1, label="Pendiente 1 (ideal)")
ax.plot(x, pk, "o", color=BLUE, label="Pico medido, k = 128 (ADC)")
pu = [M(f"USB_V1_1000Hz_{l}dBFS")[128] for l in (0, -12, -40)]
ax.plot([0, -12, -40], pu, "s", color=ORANGE, mfc="none", label="Inyectado por USB (sin ADC)")
ax.plot(x, x, ":", color=ORANGE, lw=1)
ax.set_xlabel("Nivel aplicado (dB)"); ax.set_ylabel("Pico en el espectro (dBFS)")
ax.set_title("V1: linealidad del nivel", fontsize=9); ax.legend(fontsize=7, loc="lower right")
ax.set_ylim(-75, 5)
save(fig, "V1_linealidad")

# V1 referencia USB
fig, ax = plt.subplots(figsize=(3.6, 2.8))
for c, l in zip((BLUE, GREEN, RED), (0, -12, -40)):
    ax.plot(f, M(f"USB_V1_1000Hz_{l}dBFS"), "-o", color=c, lw=1, ms=2.5, label=f"{l} dBFS → {M(f'USB_V1_1000Hz_{l}dBFS')[128]:.2f}")
spec_axes(ax, title="V1 de referencia (inyectado por USB, sin ADC)")
ax.set_xlim(960, 1040); ax.legend(fontsize=7, loc="upper right", title="Aplicado → pico k = 128", title_fontsize=7)
save(fig, "V1_USB_referencia")

# ---------------------------------------------------------------- V2 ----
fig, axs = plt.subplots(1, 2, figsize=(7.2, 2.9))
for ax, (n1, n2, ttl, ylim) in zip(axs, [("ADC_V1_1000Hz_0dB", "ADC_V2_1003.9Hz_0dB", "(a) ADC del ESP32 (bocina → micrófono)", (-90, -15)),
                                         ("USB_V1_1000Hz_0dBFS", "USB_V2_1003.9Hz_0dBFS", "(b) Inyectado por USB (sin ADC)", (-80, 8))]):
    y1 = stems(ax, n1, 124, 132, BLUE, "V1: 1000 Hz (k = 128)", dx=-1.1)
    y2 = stems(ax, n2, 124, 132, ORANGE, "V2: 1003.9 Hz (k = 128.5)", dx=1.1)
    ax.set_xlim(f[124] - 5, f[132] + 5); ax.set_ylim(*ylim)
    ax.set_xlabel("Frecuencia (Hz)"); ax.set_ylabel("Magnitud (dBFS)"); ax.set_title(ttl, fontsize=9)
    ax.axvline(1003.90625, color=ORANGE, ls=":", lw=0.8)
fig.suptitle("V2: tono entre dos bins — los bins 128 y 129 quedan iguales (pérdida por scalloping de Hann)", fontsize=9.5)
fig.tight_layout(rect=(0, 0.07, 1, 1))
fig.legend(*axs[0].get_legend_handles_labels(), loc="lower center", ncol=2, fontsize=8, frameon=False)
save(fig, "V2_entre_bins")

# ---------------------------------------------------------------- V3 ----
fig, axs = plt.subplots(2, 1, figsize=(7.2, 5.0), sharex=True)
for ax, (n, ttl) in zip(axs, [("ADC_V3_cuadrada_500Hz", "(a) ADC del ESP32: bocina → micrófono → Sallen-Key → GPIO34"),
                              ("USB_V3_cuadrada_500Hz", "(b) Inyectado por USB (sin ADC): referencia del procesamiento")]):
    m = M(n)
    ax.plot(f, m, color=BLUE, lw=0.8)
    for h in range(1, 16):
        k = 64 * h
        ax.plot(f[k], m[k], "o" if h % 2 else "x", color=RED if h % 2 else GRAY, ms=4)
        if h % 2 and h <= 9:
            ax.annotate(f"{h}º", (f[k], m[k]), (0, 4), textcoords="offset points", ha="center", fontsize=7)
    spec_axes(ax, title=ttl)
    if ax is axs[0]: ax.set_xlabel("")
axs[0].plot([], [], "o", color=RED, ms=4, label="Armónicos impares")
axs[0].plot([], [], "x", color=GRAY, ms=4, label="Armónicos pares")
axs[0].legend(fontsize=7, loc="upper right")
fig.suptitle("V3: onda cuadrada de 500 Hz (armónicos en múltiplos de k = 64)", fontsize=9.5)
fig.tight_layout(); save(fig, "V3_cuadrada_500Hz")

# V3 tabla gráfica: nivel relativo de armónicos vs teoría
h = np.arange(1, 10)
fig, ax = plt.subplots(figsize=(3.6, 2.8))
th = np.where(h % 2 == 1, 20 * np.log10(1 / h), np.nan)
ax.plot(h, th, "_", color="k", ms=14, mew=2, label="Teoría 20·log₁₀(1/k)")
for n, c, mk, lab in [("USB_V3_cuadrada_500Hz", ORANGE, "s", "USB (sin ADC)"), ("ADC_V3_cuadrada_500Hz", BLUE, "o", "ADC (bocina → mic)")]:
    m = M(n); r = m[64 * h] - m[64]
    ax.plot(h, np.maximum(r, -60), mk, color=c, mfc="none" if mk == "s" else c, ms=4.5, label=lab)
ax.set_xticks(h); ax.set_ylim(-62, 6)
ax.set_xlabel("Armónico k"); ax.set_ylabel("Nivel relativo a la fundamental (dB)")
ax.text(5, -57, "pares USB: −120 dBFS (ausentes)", fontsize=6.5, ha="center", color=ORANGE)
ax.set_title("V3: armónicos de la cuadrada", fontsize=9); ax.legend(fontsize=7, loc="center right")
save(fig, "V3_armonicos")

# ---------------------------------------------------------------- V4 ----
for src, names, ttl, ylim in [
        ("ADC", ["ADC_V4_7kHz", "ADC_V4_9kHz", "ADC_V4_12kHz"],
         "V4 con el ADC del ESP32 (bocina → micrófono → Sallen-Key → GPIO34)", (-110, -20)),
        ("USB", ["USB_V4_7kHz", "USB_V4_9kHz", "USB_V4_12kHz"],
         "V4 de referencia: WAV a 48 kHz inyectado por USB con muestreo puntual a 16 kHz (sin filtro)", (-120, 0))]:
    fig, axs = plt.subplots(3, 1, figsize=(7.2, 6.0), sharex=True)
    for ax, n, fin, falias, kk in zip(axs, names, (7000, 9000, 12000), (7000, 7000, 4000), (896, 896, 512)):
        m = M(n)
        if src == "ADC":
            ax.plot(f, M("ADC_silencio"), color=GRAY, lw=0.6, label="Sin señal (piso)")
        ax.plot(f, m, color=BLUE, lw=0.8, label="Medido")
        ax.axvline(falias, color=RED, ls="--", lw=0.8)
        ax.axvline(8000, color=ORANGE, lw=1.2)
        txt = f"aplicado {fin / 1000:g} kHz → aparece en {falias / 1000:g} kHz (k = {kk}): {m[kk]:.1f} dBFS"
        if src == "ADC" and fin == 12000:
            txt = f"aplicado 12 kHz → esperado en 4 kHz (k = 512): {m[kk]:.1f} dBFS, en el piso de ruido"
        spec_axes(ax); ax.set_ylim(*ylim); ax.set_title(txt, fontsize=8.5, loc="left")
        if ax is not axs[-1]: ax.set_xlabel("")
    axs[0].legend(fontsize=7, loc="upper left")
    axs[0].text(7950, ylim[1] - 6, "fs/2", color=ORANGE, ha="right", fontsize=8)
    fig.suptitle(ttl, fontsize=9.5)
    fig.tight_layout(); save(fig, f"V4_alias_{src}")

# ----------------------------------------------- formas de onda (osciloscopio) ----
fig, axs = plt.subplots(1, 2, figsize=(7.2, 2.6))
for ax, n, ttl in zip(axs, ["ADC_V1_1000Hz_0dB", "ADC_V3_cuadrada_500Hz"], ["Seno 1000 Hz (V1, 0 dB)", "Cuadrada 500 Hz (V3)"]):
    z = L(n); x = z["scope"][-1]; cal = z["cal"]
    v = codes_to_volts(x, cal)
    t = np.arange(len(v)) / 16000 * 1000
    ax.plot(t[:256], v[:256], color=GREEN, lw=1)
    ax.axhline(1.65, color=GRAY, ls="--", lw=0.7)
    ax.set_xlabel("Tiempo (ms)"); ax.set_ylabel("Voltaje en GPIO34 (V)"); ax.set_title(ttl, fontsize=9)
fig.suptitle("Forma de onda en GPIO34 enviada por el ESP32 (osciloscopio de diagnóstico)", fontsize=9.5)
fig.tight_layout(); save(fig, "formas_de_onda_GPIO34")
