"""
test_pipeline.py - Pruebas sin hardware de TODA la cadena (excepto drivers del ESP32).

  1. Réplica en NumPy del firmware (src/dsp.h) -> verifica Tabla 2, scalloping (V2),
     armónicos de la cuadrada (V3), aliasing (V4).
  2. Si hay g++, compara dsp.h compilado en la PC contra la réplica (mismo código del ESP32).
  3. Parser del protocolo: ruido previo, fragmentación aleatoria, tramas perdidas,
     falsas sincronías, estadísticas.
  4. Detección de notas sobre los WAV de prueba (latencia < 1 s, Extra B).

Uso:  python tests/test_pipeline.py
"""
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

# Consolas de Windows con página de códigos distinta de UTF-8 (p. ej. cp932/cp1252)
# no pueden imprimir acentos: se fuerza UTF-8 en la salida.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pc"))

from actividad2_receptor.protocolo import (FrameParser, build_command, build_samples_commands, build_scope_packet, build_spec_frame, build_stats_packet,
                      dequantize, DF, N_BINS, FS, N_FFT)                      # noqa: E402
from pruebas_sin_hardware.fuentes_audio import WavSource, ToneSource, to_adc_codes                  # noqa: E402
from extra_b_notas.detector_notas import NoteDetector, NoteTracker                            # noqa: E402
from extra_a_diagnostico.diagnostico import diagnose, measure                   # noqa: E402

N, HOP = N_FFT, 800
AUDIO = os.path.join(ROOT, "pc", "pruebas_sin_hardware", "audios")
_fails = []


def check(name, ok, detail=""):
    print(f"[{'OK ' if ok else 'FALLA'}] {name} {detail}")
    if not ok:
        _fails.append(name)


# ----------------------------------------------------------------------------
# Réplica del firmware
# ----------------------------------------------------------------------------
_n = np.arange(N)
_w = 0.5 * (1 - np.cos(2 * np.pi * _n / (N - 1)))


def fw_frame(codes):
    x = codes.astype(np.float64)
    x = x - x.mean()
    X = np.fft.fft(x * _w)[:N_BINS]
    db = np.clip(20 * np.log10(np.abs(X) / (2048 * 2048 / 4) + 1e-12), -120, 0)
    return np.floor((db + 120) * 255 / 120 + 1e-3).astype(np.uint8)


def fw_stream(codes):
    """Tramas de 2048 muestras con salto de 800 (como la tarea de adquisición)."""
    out, i = [], 0
    while i + N <= len(codes):
        out.append(fw_frame(codes[i:i + N]))
        i += HOP
    return out


def tone_codes(f, amp_db, n=N, wave="Sinusoide"):
    s = ToneSource(wave, f, amp_db)
    return to_adc_codes(s.read(n))


def peak(q):
    k = int(np.argmax(q[1:])) + 1
    return k, dequantize(q)[k]


# ----------------------------------------------------------------------------
print("== 1. Teoría (réplica del firmware) ==")
for amp_db, expect in ((0, 255), (-12.04, 229), (-40, 170)):
    q = fw_frame(tone_codes(1000.0, amp_db))
    k, d = peak(q)
    check(f"Tabla 2: seno 1 kHz {amp_db} dBFS -> bin 128, q~{expect}", k == 128 and abs(int(q[128]) - expect) <= 1,
          f"(k={k}, q={q[128]}, {d:.2f} dB)")

q1 = fw_frame(tone_codes(1000.0, 0))
q2 = fw_frame(tone_codes(1003.9, 0))
drop = dequantize(q1)[128] - dequantize(q2)[[128, 129]].max()
check("V2: scalloping de Hann ~1.42 dB", abs(drop - 1.42) < 0.6, f"(caída medida {drop:.2f} dB)")

sq = ToneSource("Sinusoide", 500, 0)  # onda cuadrada limitada en banda
t = np.arange(N) / FS
x = sum((4 / (np.pi * k)) * np.sin(2 * np.pi * 500 * k * t) for k in range(1, 16, 2)) * 0.75
qs = dequantize(fw_frame(to_adc_codes(x)))
ref = qs[64]
errs = [abs((qs[64 * k] - ref) - 20 * np.log10(1 / k)) for k in (3, 5, 7, 9)]
check("V3: armónicos impares de la cuadrada = 20log10(1/k)", max(errs) < 1.0, f"(error máx {max(errs):.2f} dB)")

for f, alias in ((7000, 7000), (9000, 7000), (12000, 4000)):
    codes = tone_codes(f, -6, wave="Sinusoide")
    k, _ = peak(fw_frame(codes))
    check(f"V4/P5: tono {f} Hz aparece en {alias} Hz", abs(k * DF - alias) < DF * 0.6, f"(bin {k} = {k * DF:.1f} Hz)")

# EXTRA Nyquist: misma cadena con otras fs (Δf = fs/2048); alias = |f − round(f/fs)·fs|
for fs_, f, alias in ((8000, 3000, 3000), (8000, 5000, 3000), (4000, 3000, 1000), (32000, 12000, 12000)):
    src_ = ToneSource("Sinusoide", f, -6)
    src_.fs = fs_
    k, _ = peak(fw_frame(to_adc_codes(src_.read(N))))
    check(f"Nyquist: fs={fs_} Hz, tono {f} Hz aparece en {alias} Hz", abs(k * fs_ / N - alias) < fs_ / N,
          f"(bin {k} = {k * fs_ / N:.1f} Hz)")

# ----------------------------------------------------------------------------
print("== 2. dsp.h compilado en la PC vs réplica ==")
if shutil.which("g++"):
    tmpdir = tempfile.mkdtemp()                          # carpeta temporal (algunos sistemas no permiten ejecutar desde el proyecto)
    exe = os.path.join(tmpdir, "host_dsp" + (".exe" if os.name == "nt" else ""))
    r = subprocess.run(["g++", "-O2", "-o", exe, os.path.join(HERE, "host_dsp_main.cpp")], capture_output=True, text=True)
    if r.returncode == 0:
        rng = np.random.default_rng(0)
        frames = [tone_codes(1000, 0), tone_codes(1003.9, -20), tone_codes(440, -40),
                  np.clip(np.rint(2048 + 300 * rng.standard_normal(N)), 0, 4095)]
        buf = b"".join(f.astype("<u2").tobytes() for f in frames)
        out = np.frombuffer(subprocess.run([exe], input=buf, capture_output=True).stdout, np.uint8).reshape(-1, N_BINS)
        dmax = max(int(np.abs(out[i].astype(int) - fw_frame(f).astype(int)).max()) for i, f in enumerate(frames))
        check("C++ (dsp.h) == réplica NumPy (|dq| <= 1)", dmax <= 1, f"(dif. máx = {dmax} cuenta)")
        shutil.rmtree(tmpdir, ignore_errors=True)
    else:
        print("   (no se pudo compilar:", r.stderr[:200], ")")
else:
    print("   (g++ no disponible: se omite)")

# ----------------------------------------------------------------------------
print("== 3. Parser del protocolo ==")
rng = np.random.default_rng(3)
qs_ = [rng.integers(0, 256, N_BINS, dtype=np.uint8) for _ in range(60)]
stream = bytearray(b"\x00\xAA\x13garbage\xAA\x55\x01")                    # basura inicial + falsa sincronía
seqs = [s for s in range(60) if s not in (10, 11, 40)]                     # 3 tramas perdidas
for s in seqs:
    stream += build_spec_frame(s, qs_[s])
    if s % 20 == 0:
        stream += build_stats_packet([1000 * s, s, 4200, 6100, 0, 0, 0, 0, 3])
p, got, st = FrameParser(), [], []
i = 0
while i < len(stream):
    n = int(rng.integers(1, 700))
    for ev in p.feed(bytes(stream[i:i + n])):
        (got if ev[0] == "frame" else st).append(ev)
    i += n
ok = len(got) == len(seqs) and all(np.array_equal(g[2], qs_[g[1]]) for g in got)
check("Parser: recupera todas las tramas con fragmentación aleatoria", ok, f"({len(got)}/{len(seqs)})")
check("Parser: detecta 3 tramas perdidas", p.lost == 3, f"(lost={p.lost})")
check("Parser: estadísticas decodificadas", len(st) == 2 and st[0][1]["proc_mean_us"] == 4200 and st[1][1]["flags"] == 3)
check("Comando: checksum", build_command(0x10, b"\x01") == b"\xA5\x5A\x10\x01\x00\x01\x12")
# El audio inyectado a fs alta (40 kHz -> 800 muestras por bloque de 20 ms) se parte en
# comandos que caben en el buffer de recepción del firmware (RX_MAX_PAYLOAD = 1100 B).
cmds = build_samples_commands(np.full(800, 2048, dtype=np.uint16))
check("Comando SAMPLES: bloques <= 1100 B y sin perder muestras",
      all(c[3] | (c[4] << 8) <= 1100 for c in cmds) and sum(c[3] | (c[4] << 8) for c in cmds) == 1600,
      f"({len(cmds)} comandos)")

xs = rng.integers(0, 4096, 1024).astype(np.uint16)
evs = FrameParser().feed(b"\x00" + build_scope_packet(7, xs, (100, 900, 1700, 2500, 3150)) + build_spec_frame(8, qs_[0]))
check("Parser: paquete de osciloscopio + trama", [e[0] for e in evs] == ["scope", "frame"]
      and np.array_equal(evs[0][2], xs) and evs[0][3] == (100, 900, 1700, 2500, 3150))

print("== 3b. Diagnóstico del circuito ==")
CAL = (0, 775, 1550, 2325, 3100)
tt = np.arange(1024) / FS
cases = {
    "a GND": (np.zeros(1024), "error"),
    "pegado a 3.3 V": (np.full(1024, 4095.0), "error"),
    "DC 0.4 V (saturado)": (530 + 3 * np.sin(2 * np.pi * 440 * tt), "error"),
    "sin señal": (2180 + 2 * rng.standard_normal(1024), "warn"),
    "recorte": (np.clip(2180 + 3000 * np.sin(2 * np.pi * 440 * tt), 0, 4095), "warn"),
    "zumbido 60 Hz": (2180 + 60 * np.sin(2 * np.pi * 60 * tt) + rng.standard_normal(1024), "warn"),
    "voz OK": (2180 + 300 * np.sin(2 * np.pi * 440 * tt) + 5 * rng.standard_normal(1024), "ok"),
}
for name, (x, want) in cases.items():
    lvl, msg = diagnose(measure(np.clip(np.rint(x), 0, 4095).astype(np.uint16), CAL))
    check(f"Diagnóstico «{name}» -> {want}", lvl == want, f"({lvl}: {msg[:55]}…)")

# ----------------------------------------------------------------------------
print("== 4. Detección de notas (Extra B) ==")


def run_notes(fname, expected, onsets, label, tol_cents=None):
    src = WavSource(os.path.join(AUDIO, fname))
    codes = to_adc_codes(src.read(int(src.duration * FS)))
    parser, det, trk = FrameParser(), NoteDetector(), NoteTracker()
    seq, results = 0, []
    for q in fw_stream(codes):
        ev = parser.feed(build_spec_frame(seq, q))[0]
        seq += 1
        t_end = (N + HOP * (seq - 1)) / FS
        res = trk.update(det.detect(dequantize(ev[2])))
        results.append((t_end, res))
    good, lat_max, worst_c = 0, 0.0, 0.0
    for j, (m, t0) in enumerate(zip(expected, onsets)):
        t1 = onsets[j + 1] if j + 1 < len(onsets) else t0 + 1.5
        hit = [(t, r) for t, r in results if t0 <= t < t1 and r is not None and r.midi == m]
        if hit:
            good += 1
            lat_max = max(lat_max, hit[0][0] - t0)
            worst_c = max(worst_c, abs(hit[-1][1].cents - (tol_cents[j] if tol_cents else 0)))
    extra = f", error de cents máx {worst_c:.1f}" if tol_cents else ""
    check(f"{label}: {good}/{len(expected)} notas, latencia máx {lat_max:.2f} s{extra}",
          good == len(expected) and lat_max < 1.0)
    return results


oct5 = [72 + i for i in range(12)]
for fname, seed, dur, gap in (("NOTAS_octava5_aleatorio_piano.wav", 2026, 1.5, 0.4),
                              ("NOTAS_octava5_aleatorio_armonico2_fuerte.wav", 7, 1.5, 0.4)):
    order = [int(m) for m in np.random.default_rng(seed).permutation(oct5)]
    onsets = [0.5 + j * (dur + gap) for j in range(12)]
    run_notes(fname, order, onsets, fname[:-4])

run_notes("NOTAS_octava5_ascendente_pura.wav", oct5, [0.5 + j * 1.6 for j in range(12)], "octava5_ascendente_pura")
run_notes("NOTAS_barrido_C2_C6.wav", list(range(36, 85)), [0.5 + j * 0.85 for j in range(49)], "barrido C2-C6 (49 teclas)")
cents = [0, 15, -25, 40, -8]
run_notes("AFINACION_La4_desafinado.wav", [69] * 5, [0.5 + j * 2.4 for j in range(5)], "afinación La4", tol_cents=cents)

# silencio / ruido no debe producir notas
for fname in ("V5_ruido_blanco.wav",):
    src = WavSource(os.path.join(AUDIO, fname))
    codes = to_adc_codes(src.read(int(src.duration * FS)))
    det, trk = NoteDetector(), NoteTracker()
    falsos = sum(trk.update(det.detect(dequantize(q))) is not None for q in fw_stream(codes))
    check("Ruido blanco no genera notas", falsos == 0, f"({falsos} falsos positivos)")

# Fundamental AUSENTE (bocina pequeña): solo armónicas 2..5. Debe dar la nota, no una octava arriba.
det = NoteDetector()
tt = np.arange(N) / FS
bad = []
for m in range(48, 84):                                  # Do3 .. Si5
    f0 = 440.0 * 2 ** ((m - 69) / 12)
    x = sum(a * np.sin(2 * np.pi * h * f0 * tt) for h, a in ((2, 0.6), (3, 0.4), (4, 0.3), (5, 0.2)) if h * f0 < 7800)
    r = det.detect(dequantize(fw_frame(to_adc_codes(0.5 * x / np.max(np.abs(x))))))
    if r is None or r.midi != m:
        bad.append((m, r.midi if r else None))
check("Fundamental ausente (solo armónicas 2-5), Do3..Si5", not bad, f"(errores: {bad})")

# ----------------------------------------------------------------------------
print("== 5. Grabaciones REALES (bocina de la PC -> micrófono -> ESP32) ==")
REAL = os.path.join(HERE, "datos_reales")


def eval_real(npz, expected, onsets, dur, audio_lat=0.15):
    d = np.load(os.path.join(REAL, npz))
    det, trk = NoteDetector(), NoteTracker()
    res = [trk.update(det.detect(dequantize(q))) for q in d["q"]]
    ok = {}
    for j, (m, t0) in enumerate(zip(expected, onsets)):
        a = t0 + audio_lat
        got = [r.midi for t, r in zip(d["t"], res) if a + 0.2 <= t < a + dur and r is not None]
        ok[m] = bool(got) and max(set(got), key=got.count) == m
    return ok


if os.path.isdir(REAL):
    order5 = [int(m) for m in np.random.default_rng(2026).permutation(oct5)]
    ok5 = eval_real("mic_octava5_aleatorio.npz", order5, [0.5 + j * 1.9 for j in range(12)], 1.5, 0.0)
    check("Real: octava 5 en orden aleatorio (prueba del profesor)", all(ok5.values()), f"({sum(ok5.values())}/12)")
    okb = eval_real("mic_barrido_C2_C6.npz", list(range(36, 85)), [0.5 + j * 0.85 for j in range(49)], 0.7)
    o36 = [okb[m] for m in range(48, 85)]
    check("Real: barrido octavas 3 a 6 (Do3..Do6)", all(o36), f"({sum(o36)}/{len(o36)}; octava 2: "
          f"{sum(okb[m] for m in range(36, 48))}/12, la bocina de laptop no reproduce < 130 Hz)")

print()
print("TODO OK" if not _fails else f"FALLARON {len(_fails)}: {_fails}")
sys.exit(1 if _fails else 0)
