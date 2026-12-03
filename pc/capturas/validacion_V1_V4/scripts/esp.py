"""Cliente sin GUI del ESP32 para las pruebas V1-V4 (usa los módulos del repo)."""
import sys, time, threading
import numpy as np
import serial

import os
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))   # carpeta pc/
sys.path.insert(0, REPO)
from actividad2_receptor.protocolo import (FrameParser, build_command, build_samples_commands, build_set_fs_command,
                                          dequantize, CMD_START, CMD_STOP, CMD_SET_SOURCE, CMD_SCOPE,
                                          CMD_RESET_STATS, SRC_ADC, SRC_PC, codes_to_volts)
from pruebas_sin_hardware.fuentes_audio import to_adc_codes
from pruebas_sin_hardware import salida_audio
from extra_a_diagnostico.diagnostico import measure


class ESP:
    def __init__(self, port="COM5"):
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = port, 921600, 0.05
        s.dtr = False; s.rts = False
        s.open()
        self.s = s
        self.p = FrameParser()
        self.lock = threading.Lock()
        self.frames = []      # (t, seq, db)
        self.scopes = []      # (t, codes, cal)
        self.stats = {}
        self.run = True
        self.inj_src = None
        threading.Thread(target=self._rx, daemon=True).start()
        threading.Thread(target=self._inj, daemon=True).start()

    def _rx(self):
        while self.run:
            d = self.s.read(max(1, self.s.in_waiting))
            if not d:
                continue
            for ev in self.p.feed(d):
                t = time.perf_counter()
                if ev[0] == "frame":
                    self.frames.append((t, ev[1], dequantize(ev[2])))
                elif ev[0] == "scope":
                    self.scopes.append((t, ev[2], ev[3]))
                else:
                    self.stats = ev[1]

    def _inj(self):
        period, nxt = 0.02, time.perf_counter()
        while self.run:
            src = self.inj_src
            if src is None:
                time.sleep(0.01); nxt = time.perf_counter(); continue
            for c in build_samples_commands(to_adc_codes(src.read(320))):
                self.send(c)
            nxt += period
            dt = nxt - time.perf_counter()
            if dt > 0: time.sleep(dt)
            elif -dt > 0.25: nxt = time.perf_counter()

    def send(self, b):
        with self.lock:
            self.s.write(b)

    def setup(self, source, scope=True, fs=16000):
        self.send(build_set_fs_command(fs))
        self.send(build_command(CMD_SET_SOURCE, bytes([source])))
        self.send(build_command(CMD_SCOPE, bytes([int(scope)])))
        self.send(build_command(CMD_START))

    def collect(self, seconds, settle=1.0):
        time.sleep(settle)
        t0 = time.perf_counter()
        time.sleep(seconds)
        fr = [f for f in self.frames if f[0] >= t0]
        sc = [x for x in self.scopes if x[0] >= t0]
        return fr, sc

    def close(self):
        self.inj_src = None
        try: self.send(build_command(CMD_SCOPE, b"\x00"))
        except Exception: pass
        self.run = False
        time.sleep(0.1)
        self.s.close()


def summarize(fr, sc):
    db = np.array([f[2] for f in fr])
    mean_db = 10 * np.log10(np.mean(10 ** (db / 10), axis=0))  # promedio en potencia
    lev = [measure(x[1], x[2]) for x in sc]
    return db, mean_db, lev
