#!/usr/bin/env python3
"""
analizador.py - Programa PRINCIPAL de la PC: receptor completo (Actividad 2) + extras.

Para ver SOLO lo que pide la Actividad 2, sin extras, revisa actividad2_receptor/receptor_basico.py.

  * Abre el puerto serie, sincroniza con 0xAA 0x55, valida N_BINS y cuenta tramas perdidas.
  * Convierte bytes a dBFS (Ec. 11) y grafica el espectro en tiempo real: eje X en Hz,
    eje Y fijo en [-120, 0] dB.  Muestra la frecuencia del pico máximo.
  * FUENTE DE SEÑAL (selector):
        - ADC del ESP32              -> el ESP32 muestrea GPIO34 (micrófono o salida de audio
                                        de la PC usada como generador).
        - Audio inyectado por USB    -> EXTRA: la GUI envía muestras al ESP32 (WAV o generador)
                                        y este aplica la MISMA cadena de procesamiento. No pasa
                                        por el ADC: sirve para probar el procesamiento sin hardware.
  * EXTRA: fs variable para la demostración del criterio de Nyquist.
  * Detecta la nota (Extra B) y la ilumina en un piano de C2 a C6.
  * Muestra estadísticas para V5 y guarda capturas (PNG + CSV) para el reporte.
"""
import csv
import glob
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime

import numpy as np
import serial
import serial.tools.list_ports
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import Qt, pyqtSignal
import pyqtgraph as pg
import pyqtgraph.exporters  # noqa: F401  (exportar PNG)

from pruebas_sin_hardware import salida_audio
from pruebas_sin_hardware.fuentes_audio import AudioSource, ToneSource, WavSource, to_adc_codes
from extra_a_diagnostico.diagnostico import V_MID, diagnose, measure, trigger_window
from extra_b_notas.detector_notas import NoteDetector, NoteTracker
from actividad2_receptor.protocolo import (CMD_RESET_STATS, CMD_SCOPE, CMD_SET_SOURCE, CMD_START, CMD_STOP, DF, FS, N_BINS,
                      SRC_ADC, SRC_PC, FrameParser, build_command, build_samples_commands,
                      codes_to_volts, dequantize, freq_axis,
                      FS_MAX, FS_MIN, build_set_fs_command)

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR = os.path.join(HERE, "pruebas_sin_hardware", "audios")
CAPTURE_DIR = os.path.join(HERE, "capturas")
BAUD = 921600
V5_SECONDS = 300                                   # V5: tramas perdidas en 5 min


# ============================================================================
# Hilos de comunicación
# ============================================================================
class SerialLink(QtCore.QThread):
    """Lee el puerto, decodifica el protocolo y emite señales; también escribe comandos."""
    frame = pyqtSignal(int, object, int, int)     # seq, q (uint8[1024]), perdidas, bytes descartados
    stats = pyqtSignal(dict)
    scope = pyqtSignal(int, object, object)       # seq, códigos crudos, tabla de calibración
    error = pyqtSignal(str)

    def __init__(self, ser: serial.Serial):
        super().__init__()
        self.ser = ser
        self.parser = FrameParser()
        self._run = True
        self._lock = threading.Lock()

    def run(self):
        while self._run:
            try:
                data = self.ser.read(max(1, self.ser.in_waiting))
            except Exception as e:               # puerto desconectado
                self.error.emit(f"Puerto serie: {e}")
                break
            if not data:
                continue
            for ev in self.parser.feed(data):
                if ev[0] == "frame":
                    self.frame.emit(ev[1], ev[2], self.parser.lost, self.parser.junk)
                elif ev[0] == "scope":
                    self.scope.emit(ev[1], ev[2], ev[3])
                else:
                    self.stats.emit(ev[1])

    def send(self, data: bytes) -> bool:
        try:
            with self._lock:
                self.ser.write(data)
            return True
        except Exception as e:
            self.error.emit(f"Escritura: {e}")
            return False

    def stop(self):
        self._run = False
        self.wait(1500)


class AudioInjector(QtCore.QThread):
    """Envía al ESP32 muestras de 12 bits a 16 kHz en tiempo real (bloques de 20 ms)."""
    finished_playback = pyqtSignal()

    CHUNK = 320                                   # 20 ms

    def __init__(self, link: SerialLink):
        super().__init__()
        self.link = link
        self.source: AudioSource = AudioSource()
        self.enabled = False
        self._run = True
        self._notified = False

    def run(self):
        period = 0.020                            # un bloque cada 20 ms
        next_t = time.perf_counter()
        while self._run:
            if not self.enabled:
                time.sleep(0.01)
                next_t = time.perf_counter()
                self._notified = False
                continue
            src = self.source
            chunk = max(1, int(round(src.fs * period)))   # 320 muestras a 16 kHz
            for cmd in build_samples_commands(to_adc_codes(src.read(chunk))):
                self.link.send(cmd)
            if src.finished and not self._notified:
                self._notified = True
                self.finished_playback.emit()
            next_t += period
            now = time.perf_counter()
            if next_t > now:
                time.sleep(next_t - now)
            elif now - next_t > 0.25:             # nos atrasamos demasiado: resincronizar
                next_t = now

    def stop(self):
        self._run = False
        self.wait(1500)


# ============================================================================
# Widgets propios: piano y medidor de afinación
# ============================================================================
def cents_color(cents: float) -> QtGui.QColor:
    a = abs(cents)
    if a <= 10:
        return QtGui.QColor("#2ecc71")            # verde: afinada
    if a <= 20:
        return QtGui.QColor("#f1c40f")            # amarillo: cerca
    if a <= 35:
        return QtGui.QColor("#e67e22")            # naranja: desafinada
    return QtGui.QColor("#e74c3c")                # rojo: muy desafinada


class PianoWidget(QtWidgets.QWidget):
    LO, HI = 36, 84                               # C2 ... C6 (49 teclas)
    WHITE = {0, 2, 4, 5, 7, 9, 11}

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(140)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.midi = None
        self.cents = 0.0

    def set_note(self, midi, cents=0.0):
        if midi != self.midi or abs(cents - self.cents) > 0.5:
            self.midi, self.cents = midi, cents
            self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        whites = [m for m in range(self.LO, self.HI + 1) if m % 12 in self.WHITE]
        pos = {m: i for i, m in enumerate(whites)}
        kw, h = self.width() / len(whites), self.height()
        font = p.font()
        font.setPointSize(7)
        p.setFont(font)
        for m in whites:                          # teclas blancas
            x = pos[m] * kw
            active = (m == self.midi)
            p.setPen(QtGui.QPen(QtGui.QColor("#444"), 1))
            p.setBrush(cents_color(self.cents) if active else QtGui.QColor("#f7f7f7"))
            p.drawRect(QtCore.QRectF(x, 0, kw, h - 1))
            if m % 12 == 0:
                p.setPen(QtGui.QColor("#000" if active else "#666"))
                p.drawText(QtCore.QRectF(x, h - 20, kw, 18), Qt.AlignmentFlag.AlignCenter, f"Do{m // 12 - 1}")
        bw, bh = kw * 0.62, h * 0.60
        for m in range(self.LO, self.HI + 1):     # teclas negras (encima)
            if m % 12 in self.WHITE or (m - 1) not in pos:
                continue
            x = (pos[m - 1] + 1) * kw - bw / 2
            active = (m == self.midi)
            p.setPen(QtGui.QPen(QtGui.QColor("#000"), 1))
            p.setBrush(cents_color(self.cents) if active else QtGui.QColor("#1b1b1b"))
            p.drawRect(QtCore.QRectF(x, 0, bw, bh))


class CentsMeter(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(34)
        self.cents = None

    def set_cents(self, c):
        self.cents = c
        self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        w, h = self.width(), self.height()
        x_of = lambda c: w / 2 + (c / 50.0) * (w / 2 - 6)          # -50..+50 cents
        # zonas simétricas: rojo exterior ... verde central
        for lim, col in ((50, "#e74c3c"), (35, "#e67e22"), (20, "#f1c40f"), (10, "#2ecc71")):
            c = QtGui.QColor(col)
            c.setAlpha(110)
            p.fillRect(QtCore.QRectF(x_of(-lim), 8, x_of(lim) - x_of(-lim), h - 16), c)
        p.setPen(QtGui.QColor("#888"))
        for c in (-50, -25, 0, 25, 50):
            p.drawLine(int(x_of(c)), 4, int(x_of(c)), h - 4)
        if self.cents is not None:
            c = max(-50.0, min(50.0, self.cents))
            p.setPen(QtGui.QPen(QtGui.QColor("#111"), 3))
            p.drawLine(int(x_of(c)), 2, int(x_of(c)), h - 2)


# ============================================================================
# Ventana principal
# ============================================================================
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Práctica 2 - Analizador de espectro ESP32")
        self.resize(1350, 820)

        self.ser = None
        self.link: SerialLink = None
        self.injector: AudioInjector = None
        self.streaming = False
        self.fs = FS                                       # fs actual (16 kHz = práctica)
        self.df = FS / 2048                                # Δf = fs/N
        self.freqs = freq_axis(self.fs)
        self.last_db = None
        self.last_note = None
        self.detector = NoteDetector()
        self.tracker = NoteTracker()
        self.times = deque(maxlen=60)
        self.frames = 0
        self.lost = 0
        self.junk = 0
        self.t_start = None
        self.dev_stats = {}
        self._mismatch = 0
        self.pc_source: AudioSource = AudioSource()
        self.v5_t0 = None                                  # inicio de la prueba V5 en curso
        self.level_hist = deque(maxlen=60)                 # nivel de las últimas 3 s (20 tramas/s)
        self.vpp_hist = deque(maxlen=15)                   # Vpp de los últimos 3 s (5 paquetes/s)
        self.last_scope_t = 0.0                            # último paquete de osciloscopio recibido
        self.scope_on_t = 0.0                              # cuándo se activó el osciloscopio

        self._build_ui()
        self.refresh_ports()
        self.refresh_wavs()
        self._apply_source_ui()
        self.update_nyquist_info()
        self.apply_x_range()

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(500)

    # ------------------------------------------------------------------ UI --
    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)

        # --- Barra de conexión ---
        top = QtWidgets.QHBoxLayout()
        self.cb_port = QtWidgets.QComboBox()
        self.cb_port.setMinimumWidth(260)
        btn_ref = QtWidgets.QPushButton("↻")
        btn_ref.setFixedWidth(34)
        btn_ref.clicked.connect(self.refresh_ports)
        self.btn_connect = QtWidgets.QPushButton("Conectar")
        self.btn_connect.clicked.connect(self.toggle_connect)
        self.btn_start = QtWidgets.QPushButton("▶ Iniciar")
        self.btn_start.setEnabled(False)
        self.btn_start.clicked.connect(self.toggle_stream)
        self.lbl_status = QtWidgets.QLabel("Desconectado")
        for w in (QtWidgets.QLabel("Puerto:"), self.cb_port, btn_ref, self.btn_connect, self.btn_start):
            top.addWidget(w)
        top.addSpacing(12)
        top.addWidget(self.lbl_status, 1)
        root.addLayout(top)

        body = QtWidgets.QHBoxLayout()
        root.addLayout(body, 1)

        # --- Columna izquierda ---
        left_box = QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(left_box)
        left.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidget(left_box)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(372)
        body.addWidget(scroll, 0)

        g_src = QtWidgets.QGroupBox("Fuente de la señal")
        v = QtWidgets.QVBoxLayout(g_src)
        self.rb_mic = QtWidgets.QRadioButton("🎤 ADC del ESP32 (micrófono o señal en GPIO34)")
        self.rb_pc = QtWidgets.QRadioButton("💻 Audio inyectado por USB (sin ADC, EXTRA)")
        self.rb_mic.setChecked(True)
        grp = QtWidgets.QButtonGroup(self)
        grp.addButton(self.rb_mic)
        grp.addButton(self.rb_pc)
        self.rb_mic.toggled.connect(self.on_source_changed)
        v.addWidget(self.rb_mic)
        v.addWidget(self.rb_pc)

        self.pc_box = QtWidgets.QWidget()
        pv = QtWidgets.QVBoxLayout(self.pc_box)
        pv.setContentsMargins(18, 0, 0, 0)
        self.cb_kind = QtWidgets.QComboBox()
        self.cb_kind.addItems(["Archivo WAV", "Generador de funciones"])
        self.cb_kind.currentIndexChanged.connect(self.on_pc_source_changed)
        pv.addWidget(self.cb_kind)
        self.stack = QtWidgets.QStackedWidget()
        pv.addWidget(self.stack)
        # página WAV
        pw = QtWidgets.QWidget()
        wl = QtWidgets.QVBoxLayout(pw)
        wl.setContentsMargins(0, 0, 0, 0)
        self.cb_wav = QtWidgets.QComboBox()
        self.cb_wav.currentIndexChanged.connect(self.on_pc_source_changed)
        rowb = QtWidgets.QHBoxLayout()
        btn_browse = QtWidgets.QPushButton("Examinar…")
        btn_browse.clicked.connect(self.browse_wav)
        btn_rst = QtWidgets.QPushButton("⏮ Reiniciar")
        btn_rst.clicked.connect(lambda: self.pc_source.reset())
        rowb.addWidget(btn_browse)
        rowb.addWidget(btn_rst)
        self.chk_loop = QtWidgets.QCheckBox("Repetir en bucle")
        self.chk_loop.setChecked(True)
        self.chk_loop.toggled.connect(self.on_pc_source_changed)
        self.lbl_wav = QtWidgets.QLabel("")
        self.lbl_wav.setWordWrap(True)
        wl.addWidget(self.cb_wav)
        wl.addLayout(rowb)
        wl.addWidget(self.chk_loop)
        wl.addWidget(self.lbl_wav)
        # página generador
        pg_ = QtWidgets.QWidget()
        gl = QtWidgets.QFormLayout(pg_)
        gl.setContentsMargins(0, 0, 0, 0)
        self.cb_wave = QtWidgets.QComboBox()
        self.cb_wave.addItems(ToneSource.WAVEFORMS)
        self.sp_freq = QtWidgets.QDoubleSpinBox()
        self.sp_freq.setRange(1.0, 24000.0)
        self.sp_freq.setDecimals(1)
        self.sp_freq.setValue(1000.0)
        self.sp_freq.setSuffix(" Hz")
        self.sp_amp = QtWidgets.QDoubleSpinBox()
        self.sp_amp.setRange(-120.0, 0.0)
        self.sp_amp.setValue(-6.0)
        self.sp_amp.setSuffix(" dBFS")
        gl.addRow("Forma:", self.cb_wave)
        gl.addRow("Frecuencia:", self.sp_freq)
        gl.addRow("Amplitud:", self.sp_amp)
        gl.addRow(QtWidgets.QLabel("Frec. > 8 kHz se aliasan (V4)."))
        for w in (self.cb_wave,):
            w.currentIndexChanged.connect(self.on_pc_source_changed)
        for w in (self.sp_freq, self.sp_amp):
            w.valueChanged.connect(self.on_pc_source_changed)
        self.stack.addWidget(pw)
        self.stack.addWidget(pg_)
        v.addWidget(self.pc_box)
        # V1–V4 CON EL ADC REAL: la salida de audio de la PC actúa como generador de funciones.
        self.chk_speaker = QtWidgets.QCheckBox("🔈 Con «ADC del ESP32»: reproducir la señal de arriba\n"
                                               "por la salida de audio de la PC (generador)")
        self.chk_speaker.setEnabled(salida_audio.disponible())
        self.chk_speaker.toggled.connect(self.update_speaker)
        v.addWidget(self.chk_speaker)
        self.lbl_src_help = QtWidgets.QLabel("")
        self.lbl_src_help.setWordWrap(True)
        self.lbl_src_help.setStyleSheet("color: #666; font-size: 11px;")
        v.addWidget(self.lbl_src_help)
        # Reiniciar el tono de la bocina cuando cambian sus parámetros (con retardo, para no
        # regenerar el WAV en cada clic del spinbox)
        self._speaker_timer = QtCore.QTimer(self)
        self._speaker_timer.setSingleShot(True)
        self._speaker_timer.timeout.connect(self.update_speaker)
        for sig in (self.cb_kind.currentIndexChanged, self.cb_wav.currentIndexChanged,
                    self.cb_wave.currentIndexChanged, self.sp_freq.valueChanged, self.sp_amp.valueChanged):
            sig.connect(lambda *_: self._speaker_timer.start(300))
        left.addWidget(g_src)

        # EXTRA: frecuencia de muestreo variable para demostrar el criterio de Nyquist
        g_fs = QtWidgets.QGroupBox("Frecuencia de muestreo (Nyquist)")
        fv = QtWidgets.QVBoxLayout(g_fs)
        # Escribe cualquier fs y presiona Enter (o usa las flechas). keyboardTracking=False:
        # el cambio se aplica al terminar de escribir, no con cada tecla.
        row_fs = QtWidgets.QHBoxLayout()
        # fs en kHz: se escribe "16" para 16 000 Hz o "1.6" para 1600 Hz. Locale C para que el
        # separador decimal sea siempre el punto, sin importar la configuración de Windows.
        self.sp_fs = QtWidgets.QDoubleSpinBox()
        self.sp_fs.setLocale(QtCore.QLocale(QtCore.QLocale.Language.C))
        self.sp_fs.setDecimals(3)
        self.sp_fs.setRange(FS_MIN / 1000, FS_MAX / 1000)
        self.sp_fs.setSingleStep(0.5)
        self.sp_fs.setValue(FS / 1000)
        self.sp_fs.setSuffix(" kHz")
        self.sp_fs.setKeyboardTracking(False)
        self.sp_fs.valueChanged.connect(self.on_fs_changed)
        btn_fs16 = QtWidgets.QPushButton("16 kHz (práctica)")
        btn_fs16.clicked.connect(lambda: self.sp_fs.setValue(FS / 1000))
        row_fs.addWidget(QtWidgets.QLabel("fs ="))
        row_fs.addWidget(self.sp_fs, 1)
        row_fs.addWidget(btn_fs16)
        fv.addLayout(row_fs)
        # Vista más allá de fs/2: dibuja el ESPEJO del espectro (|X[N-k]| = |X[k]|), no datos nuevos
        # Vista del eje X. Más allá de fs/2 NO hay datos nuevos: el espectro de una señal
        # muestreada se repite cada fs y, dentro de cada periodo, se refleja en fs/2.
        # El dato es el ancho de la vista en múltiplos de fs.
        self.cb_view = QtWidgets.QComboBox()
        self.cb_view.addItem("Vista: medido, 0 – fs/2 (práctica)", 0.5)
        self.cb_view.addItem("Vista: 1 periodo, 0 – fs (con espejo)", 1.0)
        self.cb_view.addItem("Vista: 2 periodos, 0 – 2·fs (repetición)", 2.0)
        self.cb_view.currentIndexChanged.connect(lambda *_: self.apply_x_range())
        fv.addWidget(self.cb_view)
        self.lbl_nyq = QtWidgets.QLabel("")
        self.lbl_nyq.setWordWrap(True)
        self.lbl_nyq.setStyleSheet("font-size: 11px;")
        fv.addWidget(self.lbl_nyq)
        for sig in (self.sp_freq.valueChanged, self.cb_kind.currentIndexChanged, self.cb_wave.currentIndexChanged):
            sig.connect(lambda *_: self.update_nyquist_info())
        left.addWidget(g_fs)

        g_dia = QtWidgets.QGroupBox("Diagnóstico del circuito (sin multímetro)")
        dv = QtWidgets.QFormLayout(g_dia)
        self.bar_level = QtWidgets.QProgressBar()
        self.bar_level.setRange(-100, 0)
        self.bar_level.setValue(-100)
        self.bar_level.setFormat("%v dBFS")
        self.lbl_level_peak = QtWidgets.QLabel("—")
        dv.addRow("Nivel (20/s):", self.bar_level)
        dv.addRow("Máx. últimos 3 s:", self.lbl_level_peak)
        self.chk_scope = QtWidgets.QCheckBox("Osciloscopio + voltímetro (GPIO34)")
        self.chk_scope.toggled.connect(self.on_scope_toggled)
        dv.addRow(self.chk_scope)
        self.lbl_dc = QtWidgets.QLabel("—")
        self.lbl_vpp = QtWidgets.QLabel("—")
        self.lbl_minmax = QtWidgets.QLabel("—")
        dv.addRow("DC (voltímetro):", self.lbl_dc)
        dv.addRow("Señal Vpp / máx. 3 s:", self.lbl_vpp)
        dv.addRow("Mín / máx:", self.lbl_minmax)
        self.lbl_diag = QtWidgets.QLabel("Activa el osciloscopio y presiona ▶ Iniciar con la fuente «ADC del ESP32».")
        self.lbl_diag.setWordWrap(True)
        self.lbl_diag.setStyleSheet("padding: 4px;")
        dv.addRow(self.lbl_diag)
        left.addWidget(g_dia)

        g_det = QtWidgets.QGroupBox("Detección de notas")
        f = QtWidgets.QFormLayout(g_det)
        self.sp_thr = QtWidgets.QDoubleSpinBox()
        self.sp_thr.setRange(-110, -20)
        self.sp_thr.setValue(self.detector.thr_db)
        self.sp_thr.setSuffix(" dBFS")
        self.sp_thr.valueChanged.connect(lambda x: setattr(self.detector, "thr_db", x))
        self.sp_a4 = QtWidgets.QDoubleSpinBox()
        self.sp_a4.setRange(400, 480)
        self.sp_a4.setValue(440.0)
        self.sp_a4.setSuffix(" Hz")
        self.sp_a4.valueChanged.connect(lambda x: setattr(self.detector, "a4", x))
        self.chk_zoom = QtWidgets.QCheckBox("Zoom 0–4 kHz")
        self.chk_zoom.toggled.connect(lambda *_: self.apply_x_range())
        f.addRow("Umbral mínimo:", self.sp_thr)
        f.addRow("La4 =", self.sp_a4)
        f.addRow(self.chk_zoom)
        left.addWidget(g_det)

        g_v5 = QtWidgets.QGroupBox("Estadísticas (V5)")
        sf = QtWidgets.QFormLayout(g_v5)
        self.lbl_frames = QtWidgets.QLabel("0")
        self.lbl_lost = QtWidgets.QLabel("0")
        self.lbl_rate = QtWidgets.QLabel("—")
        self.lbl_elapsed = QtWidgets.QLabel("—")
        self.lbl_proc = QtWidgets.QLabel("—")
        self.lbl_drops = QtWidgets.QLabel("—")
        sf.addRow("Tramas recibidas:", self.lbl_frames)
        sf.addRow("Tramas perdidas (contador):", self.lbl_lost)
        sf.addRow("Tasa de actualización:", self.lbl_rate)
        sf.addRow("Tiempo transcurrido:", self.lbl_elapsed)
        sf.addRow("ESP32: proc. media / máx:", self.lbl_proc)
        sf.addRow("ESP32: descartes adq/tx/inj/adc:", self.lbl_drops)
        btn_rs = QtWidgets.QPushButton("Reiniciar estadísticas")
        btn_rs.clicked.connect(self.reset_stats)
        sf.addRow(btn_rs)
        self.btn_v5 = QtWidgets.QPushButton(f"⏱ Prueba V5 automática ({V5_SECONDS // 60} min)")
        self.btn_v5.clicked.connect(self.toggle_v5)
        sf.addRow(self.btn_v5)
        left.addWidget(g_v5)

        g_cap = QtWidgets.QGroupBox("Capturas para el reporte")
        cv = QtWidgets.QVBoxLayout(g_cap)
        btn_cap = QtWidgets.QPushButton("📷 Guardar captura (PNG + CSV)")
        btn_cap.clicked.connect(self.capture)
        self.lbl_cap = QtWidgets.QLabel("")
        self.lbl_cap.setWordWrap(True)
        cv.addWidget(btn_cap)
        cv.addWidget(self.lbl_cap)
        left.addWidget(g_cap)
        left.addStretch(1)

        for w in (g_src, g_fs, g_dia, g_det, g_v5, g_cap):
            w.setFixedWidth(350)

        # --- Columna derecha ---
        right = QtWidgets.QVBoxLayout()
        body.addLayout(right, 1)

        pg.setConfigOptions(antialias=True, background="#101418", foreground="#d0d6dc")
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Frecuencia", units="Hz")
        self.plot.setLabel("left", "Magnitud", units="dBFS")
        self.plot.setYRange(-120, 0, padding=0)            # eje vertical FIJO
        self.plot.setXRange(0, FS / 2, padding=0)
        self.plot.setLimits(xMin=0, xMax=FS / 2, yMin=-120, yMax=0)
        self.plot.setMouseEnabled(x=True, y=False)
        self.plot.showGrid(x=True, y=True, alpha=0.3)
        self.curve = self.plot.plot(self.freqs, np.full(N_BINS, -120.0), pen=pg.mkPen("#3fb6ff", width=1.5))
        self.peak_line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#ff5a5a", style=QtCore.Qt.PenStyle.DashLine))
        self.plot.addItem(self.peak_line)
        # Imágenes del espectro (espejos y copias), en gris punteado para no confundirlas con lo
        # medido. connect="finite": los NaN separan los tramos de cada periodo.
        self.curve_images = self.plot.plot([], [], connect="finite",
                                           pen=pg.mkPen("#8a9199", width=1.0, style=QtCore.Qt.PenStyle.DotLine))
        self.fold_lines = []                     # líneas verticales en m·fs/2 (se crean al cambiar la vista)
        right.addWidget(self.plot, 1)

        self.scope_plot = pg.PlotWidget()
        self.scope_plot.setLabel("bottom", "Tiempo", units="ms")
        self.scope_plot.setLabel("left", "Voltaje en GPIO34", units="V")
        self.scope_plot.setYRange(0, 3.3, padding=0)
        self.scope_plot.setXRange(0, 32, padding=0)
        self.scope_plot.setMouseEnabled(x=False, y=True)
        self.scope_plot.showGrid(x=True, y=True, alpha=0.3)
        self.scope_plot.addItem(pg.InfiniteLine(pos=V_MID, angle=0, pen=pg.mkPen("#888", style=QtCore.Qt.PenStyle.DashLine)))
        self.scope_curve = self.scope_plot.plot([], [], pen=pg.mkPen("#7CFC00", width=1.5))
        self.scope_plot.setFixedHeight(210)
        self.scope_plot.setVisible(False)
        right.addWidget(self.scope_plot)

        self.lbl_peak = QtWidgets.QLabel("Pico máximo: —")
        self.lbl_peak.setStyleSheet("font-size: 15px; font-weight: bold;")
        right.addWidget(self.lbl_peak)

        note_row = QtWidgets.QHBoxLayout()
        self.lbl_note = QtWidgets.QLabel("—")
        self.lbl_note.setMinimumWidth(240)
        self.lbl_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_note.setStyleSheet("font-size: 54px; font-weight: bold;")
        nv = QtWidgets.QVBoxLayout()
        self.lbl_note_info = QtWidgets.QLabel("Sin nota detectada")
        self.lbl_note_info.setStyleSheet("font-size: 15px;")
        self.meter = CentsMeter()
        nv.addWidget(self.lbl_note_info)
        nv.addWidget(self.meter)
        note_row.addWidget(self.lbl_note)
        note_row.addLayout(nv, 1)
        right.addLayout(note_row)

        self.piano = PianoWidget()
        right.addWidget(self.piano)
        leg = QtWidgets.QLabel("🟢 ±10¢ afinada   🟡 ±20¢ cerca   🟠 ±35¢ desafinada   🔴 >35¢ muy desafinada")
        right.addWidget(leg)

    # ------------------------------------------------------------ puertos ---
    def refresh_ports(self):
        self.cb_port.clear()
        for p in serial.tools.list_ports.comports():
            self.cb_port.addItem(f"{p.device} - {p.description}", p.device)

    def refresh_wavs(self):
        self.cb_wav.blockSignals(True)
        self.cb_wav.clear()
        for path in sorted(glob.glob(os.path.join(AUDIO_DIR, "*.wav"))):
            self.cb_wav.addItem(os.path.basename(path), path)
        self.cb_wav.blockSignals(False)

    def browse_wav(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Elegir WAV", AUDIO_DIR, "WAV (*.wav)")
        if path:
            self.cb_wav.blockSignals(True)
            self.cb_wav.insertItem(0, os.path.basename(path), path)
            self.cb_wav.setCurrentIndex(0)
            self.cb_wav.blockSignals(False)
            self.on_pc_source_changed()

    def toggle_connect(self):
        if self.link is not None:
            self.disconnect_port()
            return
        dev = self.cb_port.currentData()
        if not dev:
            self.lbl_status.setText("No hay puerto seleccionado")
            return
        try:
            ser = serial.Serial()
            ser.port, ser.baudrate, ser.timeout = dev, BAUD, 0.05
            ser.dtr = False                      # evita reiniciar el ESP32 al abrir (si la placa lo permite)
            ser.rts = False
            ser.open()
        except Exception as e:
            self.lbl_status.setText(f"No se pudo abrir {dev}: {e}  (¿Serial Monitor abierto?)")
            return
        self.ser = ser
        self.link = SerialLink(ser)
        self.link.frame.connect(self.on_frame)
        self.link.stats.connect(self.on_stats)
        self.link.scope.connect(self.on_scope)
        self.link.error.connect(self.on_error)
        self.link.start()
        self.injector = AudioInjector(self.link)
        self.injector.finished_playback.connect(lambda: self.lbl_wav.setText("Fin del archivo (silencio)."))
        self.injector.start()
        self.btn_connect.setText("Desconectar")
        self.btn_start.setEnabled(True)
        self.cb_port.setEnabled(False)
        self.lbl_status.setText(f"Conectado a {dev}; esperando al ESP32…")
        self.on_pc_source_changed()
        self.link.send(build_command(CMD_SET_SOURCE, bytes([self.desired_source()])))
        self.link.send(build_command(CMD_SCOPE, bytes([int(self.chk_scope.isChecked())])))
        self.link.send(build_set_fs_command(self.fs))

    def disconnect_port(self):
        if self.streaming:
            self.toggle_stream()
        if self.injector:
            self.injector.stop()
            self.injector = None
        if self.link:
            self.link.stop()
            self.link = None
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None
        self.btn_connect.setText("Conectar")
        self.btn_start.setEnabled(False)
        self.cb_port.setEnabled(True)
        self.lbl_status.setText("Desconectado")

    def on_error(self, msg):
        self.lbl_status.setText(msg)
        QtCore.QTimer.singleShot(0, self.disconnect_port)

    # ------------------------------------------------------------- fuente ---
    def desired_source(self):
        return SRC_ADC if self.rb_mic.isChecked() else SRC_PC

    def _apply_source_ui(self):
        # La selección WAV/generador sirve en los dos modos: en «inyectado» viaja por USB al
        # ESP32; en «ADC» (con la casilla 🔈) sale por la tarjeta de sonido hacia GPIO34.
        self.pc_box.setVisible(True)
        self.stack.setCurrentIndex(self.cb_kind.currentIndex())
        if self.rb_pc.isChecked():
            self.lbl_src_help.setText("EXTRA: las muestras van por USB y NO pasan por el ADC. Sirve para "
                                      "comprobar el procesamiento, no el muestreo.")
        else:
            self.lbl_src_help.setText("Mide lo que entra a GPIO34. Para V1–V4 sin generador: conecta la "
                                      "salida de audífonos de la PC a GPIO34 (ver docs/VALIDACION.md) y "
                                      "marca 🔈.")

    def update_speaker(self, *_):
        """Reproduce (o detiene) la señal elegida por la salida de audio de la PC."""
        play = (self.chk_speaker.isChecked() and self.rb_mic.isChecked() and self.streaming)
        if not play:
            salida_audio.detener()
            return
        if self.cb_kind.currentIndex() == 0:
            path = self.cb_wav.currentData()
            if path:
                salida_audio.reproducir_wav(path)
        else:
            salida_audio.reproducir_tono(self.cb_wave.currentText(), self.sp_freq.value(), self.sp_amp.value())

    # ------------------------------------------------- Nyquist (EXTRA) ---
    def on_fs_changed(self, *_):
        """Cambia fs: avisa al ESP32 y ajusta eje de frecuencia, Δf, detector y fuentes."""
        self.fs = int(round(self.sp_fs.value() * 1000))
        self.df = self.fs / 2048
        self.freqs = freq_axis(self.fs)
        self.detector.df = self.df
        self.tracker.reset()
        self.pc_source.fs = self.fs
        if isinstance(self.pc_source, WavSource):
            self.pc_source.reset()               # el WAV vuelve al inicio: la fase de muestreo es repetible
        self.update_wav_label()
        self.apply_x_range()
        self.scope_plot.setXRange(0, 512 * 1000.0 / self.fs, padding=0)
        self.curve.setData(self.freqs, np.full(N_BINS, -120.0))
        self.level_hist.clear()
        if self.link:
            self.link.send(build_set_fs_command(self.fs))
        self.update_nyquist_info()

    def view_periods(self) -> float:
        """Ancho de la vista en múltiplos de fs: 0.5 (solo lo medido), 1 o 2."""
        return float(self.cb_view.currentData())

    def apply_x_range(self):
        """Eje X de 0 a (vista)·fs. Con zoom: 0..4 kHz. Dibuja una línea en cada múltiplo de fs/2."""
        x_max = self.fs * self.view_periods()
        self.plot.setLimits(xMin=0, xMax=x_max, yMin=-120, yMax=0)
        self.plot.setXRange(0, min(4000, x_max) if self.chk_zoom.isChecked() else x_max, padding=0)
        for line in self.fold_lines:
            self.plot.removeItem(line)
        self.fold_lines = []
        n_folds = int(round(2 * self.view_periods()))           # fs/2, fs, 3fs/2, ... hasta el borde
        names = {1: "fs/2", 2: "fs", 3: "3fs/2", 4: "2fs"}
        for m in range(1, n_folds):
            color = "#f39c12" if m % 2 else "#c0392b"            # naranja: espejo; rojo: inicio de periodo
            line = pg.InfiniteLine(pos=m * self.fs / 2, angle=90, pen=pg.mkPen(color, width=1.2),
                                   label=names.get(m, f"{m}fs/2"),
                                   labelOpts={"position": 0.95, "color": color})
            self.plot.addItem(line)
            self.fold_lines.append(line)
        if n_folds <= 1:
            self.curve_images.setData([], [])

    def spectrum_images(self, db: np.ndarray):
        """Imágenes del espectro medido (0..fs/2) en el resto de la vista.

        El espectro de una señal muestreada es periódico con periodo fs y, como la señal es
        real, simétrico dentro de cada periodo. Un componente en f aparece en m·fs + f (copias)
        y en m·fs - f (espejos), para todo entero m.
        """
        f, y = self.freqs[1:], db[1:]                            # bin 0 sin significado físico
        xs, ys = [], []
        periods = int(np.ceil(self.view_periods()))
        for m in range(periods + 1):
            if m > 0:                                            # copia trasladada: m·fs + f
                xs += [m * self.fs + f, [np.nan]]
                ys += [y, [np.nan]]
            xs += [(m + 1) * self.fs - f, [np.nan]]              # espejo: (m+1)·fs - f
            ys += [y, [np.nan]]
        return np.concatenate(xs), np.concatenate(ys)

    def update_wav_label(self):
        """Describe el WAV elegido y, si su frecuencia difiere de fs, cómo se remuestrea en modo USB."""
        src = self.pc_source
        if not isinstance(src, WavSource):
            return
        txt = f"{src.name}: {src.duration:.1f} s @ {src.rate} Hz"
        if src.rate != self.fs:
            txt += f"  (modo USB: se remuestrea de {src.rate} a {self.fs} Hz sin filtro antialiasing)"
        self.lbl_wav.setText(txt)

    def update_nyquist_info(self):
        """Explica qué debe verse según el criterio de Nyquist (fs > 2·B)."""
        fs, nyq = self.fs, self.fs / 2
        txt = (f"fs/2 = {nyq:g} Hz (Nyquist) · Δf = {self.df:.4g} Hz · "
               f"{'práctica: Tabla 1' if fs == FS else 'muestreo puro, sin promedio'}<br>")
        if self.cb_kind.currentIndex() == 1 and self.cb_wave.currentText() == "Sinusoide":
            f = self.sp_freq.value()
            alias = abs(f - round(f / fs) * fs)            # frecuencia aparente (plegada a 0..fs/2)
            if f < nyq:
                txt += f"<b style='color:#1e8449'>✓ {f:g} Hz &lt; fs/2: se ve en su lugar</b> (fs = {fs / f:.2f}·f)"
            elif f == nyq:
                txt += (f"<b style='color:#b9770e'>⚠ {f:g} Hz = fs/2 justo en Nyquist:</b> solo 2 muestras por "
                        f"ciclo; la amplitud depende de la fase y cae en el bin 1024, que no se transmite")
            else:
                txt += (f"<b style='color:#c0392b'>✗ {f:g} Hz &gt; fs/2: aliasing, aparece en {alias:g} Hz</b> "
                        f"(|f − {round(f / fs)}·fs|)")
        else:
            txt += ("Con el micrófono: el Sallen-Key corta en ~2.3 kHz, así que con fs &lt; 4.6 kHz el "
                    "filtro ya no evita el aliasing.")
        self.lbl_nyq.setText(txt)

    def on_source_changed(self):
        self._apply_source_ui()
        self.tracker.reset()
        if self.link:
            self.link.send(build_command(CMD_SET_SOURCE, bytes([self.desired_source()])))
            self.injector.enabled = self.streaming and self.desired_source() == SRC_PC
        self.on_pc_source_changed()
        self.update_speaker()

    def on_pc_source_changed(self, *_):
        self.stack.setCurrentIndex(self.cb_kind.currentIndex())
        if self.cb_kind.currentIndex() == 0:                 # WAV
            path = self.cb_wav.currentData()
            if not path:
                self.lbl_wav.setText("No hay WAV: ejecute pruebas_sin_hardware/generar_audios.py")
                src = AudioSource()
            else:
                cur = self.pc_source
                if isinstance(cur, WavSource) and cur.name == os.path.basename(path):
                    cur.loop = self.chk_loop.isChecked()
                    return
                try:
                    src = WavSource(path, loop=self.chk_loop.isChecked())
                    src.fs = self.fs
                    self.pc_source = src
                    self.update_wav_label()
                except Exception as e:
                    self.lbl_wav.setText(f"Error al leer WAV: {e}")
                    src = AudioSource()
        else:                                                # generador
            cur = self.pc_source
            if isinstance(cur, ToneSource):                  # actualizar sin perder la fase
                cur.waveform, cur.freq, cur.amp_db = self.cb_wave.currentText(), self.sp_freq.value(), self.sp_amp.value()
                return
            src = ToneSource(self.cb_wave.currentText(), self.sp_freq.value(), self.sp_amp.value())
            src.fs = self.fs
        self.pc_source = src
        if self.injector:
            self.injector.source = src

    # ------------------------------------------------------- start / stop ---
    def toggle_stream(self):
        if not self.link:
            return
        if not self.streaming:
            self.reset_stats(send=False)
            self.pc_source.reset()
            self.link.send(build_command(CMD_SET_SOURCE, bytes([self.desired_source()])))
            self.link.send(build_command(CMD_START))
            self.streaming = True
            self.t_start = time.perf_counter()
            self.injector.source = self.pc_source
            self.injector.enabled = (self.desired_source() == SRC_PC)
            self.btn_start.setText("■ Detener")
            self.update_speaker()
        else:
            if self.v5_t0 is not None:
                self.toggle_v5()                             # detener cancela la prueba V5
            self.injector.enabled = False
            self.link.send(build_command(CMD_STOP))
            self.streaming = False
            self.btn_start.setText("▶ Iniciar")
            self.update_speaker()

    def reset_stats(self, send=True):
        if self.link:
            self.link.parser.reset_counters()
            if send:
                self.link.send(build_command(CMD_RESET_STATS))
        self.frames = self.lost = self.junk = 0
        self.times.clear()
        self.tracker.reset()
        self.t_start = time.perf_counter() if self.streaming or not send else None
        self.lbl_frames.setText("0")
        self.lbl_lost.setText("0")

    # ------------------------------------------------------------ datos -----
    def on_frame(self, seq, q, lost, junk):
        """Se ejecuta por cada trama recibida (20 veces por segundo).

        [PDF 5.2 c] bytes -> dB con la Ec. (11)
        [PDF 5.2 d] gráfica en tiempo real: eje X en Hz (f_k = k·7.8125), eje Y fijo [-120, 0]
        [PDF 5.2 e] frecuencia del pico máximo
        [Extra B]   detección de nota y piano
        """
        self.frames += 1
        self.lost, self.junk = lost, junk
        self.times.append(time.perf_counter())             # [V5] tasa de actualización medida en la PC
        db = dequantize(q)                                   # Ec. (11)
        self.last_db = db
        # Nivel total (suma de potencias de los bins 2..1023; Hann reparte un tono en ~1.5 bins)
        lvl = float(10.0 * np.log10(np.sum(10.0 ** (db[2:] / 10.0)) / 1.5 + 1e-30))
        self.level_hist.append(lvl)
        self.bar_level.setValue(int(max(-100, min(0, lvl))))
        self.lbl_level_peak.setText(f"{max(self.level_hist):.0f} dBFS")
        self.curve.setData(self.freqs, db)
        if self.view_periods() > 0.5:
            self.curve_images.setData(*self.spectrum_images(db))

        # [5.2 e] Pico máximo. Se ignora el bin 0 (sin significado físico tras quitar DC).
        # Se muestra el bin entero k y la frecuencia refinada con interpolación parabólica
        # (mejor que Δf), la misma técnica que usa el detector de notas.
        k = int(np.argmax(db[1:])) + 1
        a, b, c = (float(db[k - 1]), float(db[k]), float(db[min(k + 1, N_BINS - 1)])) if k > 0 else (0, 0, 0)
        den = a - 2 * b + c
        p = 0.0 if den > -1e-6 else max(-0.5, min(0.5, 0.5 * (a - c) / den))
        f_pk = (k + p) * self.df
        self.peak_line.setPos(f_pk)
        self.lbl_peak.setText(f"Pico máximo: {f_pk:8.1f} Hz   (bin k = {k} → {k * self.df:.1f} Hz)   {b:6.1f} dBFS")

        # Nota
        res = self.tracker.update(self.detector.detect(db))
        self.last_note = res
        if res:
            self.lbl_note.setText(res.name_es)
            self.lbl_note_info.setText(f"{res.name_en}   ·   {res.f0:.1f} Hz   ·   {res.cents:+.0f} ¢   ·   {res.level_db:.0f} dBFS")
            self.meter.set_cents(res.cents)
            self.piano.set_note(res.midi, res.cents)
        else:
            self.lbl_note.setText("—")
            self.lbl_note_info.setText("Sin nota detectada")
            self.meter.set_cents(None)
            self.piano.set_note(None)

    def on_scope_toggled(self, on):
        self.scope_plot.setVisible(on)
        if self.link:
            self.link.send(build_command(CMD_SCOPE, bytes([int(on)])))
        if not on:
            for w in (self.lbl_dc, self.lbl_vpp, self.lbl_minmax):
                w.setText("—")

    def on_scope(self, seq, codes, cal):
        if not self.chk_scope.isChecked():
            return
        self.last_scope_t = time.perf_counter()
        m = measure(codes, cal, self.fs)
        self.vpp_hist.append(m.vpp)
        self.lbl_dc.setText(f"{m.dc:.3f} V   (códigos {int(codes.mean())})")
        # V1: para un seno, A = √2·RMS (en cuentas) y su nivel teórico es 20·log10(A/2048) dBFS.
        # Es una medición en el TIEMPO, independiente de la FFT: se compara con el pico del espectro.
        self.lbl_vpp.setText(f"{1000 * m.vpp:.0f} mVpp  /  {1000 * max(self.vpp_hist):.0f} mVpp\n"
                             f"seno ≈ {m.level_dbfs:.1f} dBFS (teoría V1)")
        self.lbl_minmax.setText(f"{m.vmin:.3f} V  /  {m.vmax:.3f} V")
        level, msg = diagnose(m)
        color = {"ok": "#1e8449", "warn": "#b9770e", "error": "#c0392b"}[level]
        self.lbl_diag.setText(msg)
        self.lbl_diag.setStyleSheet(f"padding: 4px; color: white; background: {color}; border-radius: 4px;")
        i0 = trigger_window(codes)
        seg = codes[i0:i0 + 512]
        self.scope_curve.setData(np.arange(len(seg)) * 1000.0 / self.fs, codes_to_volts(seg, cal))

    def on_stats(self, d):
        self.dev_stats = d
        flags = d["flags"]
        dev_src, dev_stream, adc_fail = flags & 1, (flags >> 1) & 1, (flags >> 2) & 1
        self.lbl_proc.setText(f"{d['proc_mean_us'] / 1000:.2f} ms / {d['proc_max_us'] / 1000:.2f} ms")
        self.lbl_drops.setText(f"{d['drop_acq']} / {d['drop_tx']} / {d['inject_overrun']} / {d['adc_overrun']}")
        dev_fs = flags >> 8
        msg = "ESP32 conectado · fuente: " + ("ADC" if dev_src == SRC_ADC else "audio inyectado por USB")
        if dev_fs:
            msg += f" · fs = {dev_fs} Hz"
        if self.link and dev_fs and dev_fs != self.fs:      # el ESP32 no tiene la fs pedida
            self.link.send(build_set_fs_command(self.fs))
        if adc_fail:
            msg += "  ⚠ el ADC no se inicializó (¿plataforma pioarduino?)"
        self.lbl_status.setText(msg)
        # Autocorrección: si el ESP32 no refleja lo que pedimos durante 2 paquetes seguidos, reenviar
        if self.link and (dev_src != self.desired_source() or bool(dev_stream) != self.streaming):
            self._mismatch += 1
            if self._mismatch >= 2:
                self.link.send(build_command(CMD_SET_SOURCE, bytes([self.desired_source()])))
                self.link.send(build_command(CMD_START if self.streaming else CMD_STOP))
                self._mismatch = 0
        else:
            self._mismatch = 0

    def tick(self):
        now = time.perf_counter()
        self.lbl_frames.setText(str(self.frames))
        self.lbl_lost.setText(f"{self.lost}   (bytes descartados: {self.junk})")
        if len(self.times) >= 2 and now - self.times[-1] < 1.5:
            self.lbl_rate.setText(f"{(len(self.times) - 1) / (self.times[-1] - self.times[0]):.2f} espectros/s")
        else:
            self.lbl_rate.setText("—")
        if self.streaming and self.t_start:
            s = int(now - self.t_start)
            self.lbl_elapsed.setText(f"{s // 60:02d}:{s % 60:02d}")
        # Llegan espectros pero no paquetes de osciloscopio: el ESP32 tiene un firmware anterior
        if (self.chk_scope.isChecked() and self.streaming and self.times and now - self.times[-1] < 1.0
                and now - max(self.last_scope_t, self.scope_on_t) > 2.5):
            self.lbl_diag.setText("Llegan espectros pero NO la forma de onda: el ESP32 tiene el firmware "
                                  "anterior. Cierra la GUI y sube el firmware (tarea «2. Firmware: compilar "
                                  "y subir al ESP32»).")
            self.lbl_diag.setStyleSheet("padding: 4px; color: white; background: #c0392b; border-radius: 4px;")
        if self.v5_t0 is not None:
            left = V5_SECONDS - (now - self.v5_t0)
            if left <= 0:
                self.finish_v5()
            else:
                self.btn_v5.setText(f"■ Cancelar prueba V5 (faltan {int(left) // 60:02d}:{int(left) % 60:02d})")

    # ------------------------------------------------------- prueba V5 ------
    def toggle_v5(self):
        """V5: corre 5 min, luego guarda tiempos de procesamiento, pérdidas y tasa medida."""
        if self.v5_t0 is not None:                           # cancelar
            self.v5_t0 = None
            self.btn_v5.setText(f"⏱ Prueba V5 automática ({V5_SECONDS // 60} min)")
            self.lbl_cap.setText("Prueba V5 cancelada.")
            return
        if not self.streaming:
            self.lbl_cap.setText("Para la prueba V5 primero conecta y presiona ▶ Iniciar.")
            return
        self.reset_stats()                                   # también reinicia los contadores del ESP32
        self.v5_t0 = time.perf_counter()
        self.lbl_cap.setText("Prueba V5 en curso: no cierres la ventana.")

    def finish_v5(self):
        dur = time.perf_counter() - self.v5_t0
        self.v5_t0 = None
        self.btn_v5.setText(f"⏱ Prueba V5 automática ({V5_SECONDS // 60} min)")
        d = self.dev_stats
        expected = dur * 20.0
        rate = self.frames / dur if dur > 0 else 0.0
        os.makedirs(CAPTURE_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(CAPTURE_DIR, f"V5_resultado_{stamp}.txt")
        lines = [
            "Práctica 2 - Prueba V5 (desempeño temporal)",
            f"Fecha:                         {stamp}",
            f"Fuente:                        {self.source_description()}",
            f"Duración:                      {dur:.1f} s",
            f"Tramas recibidas en la PC:     {self.frames}   (esperadas a 20/s: {expected:.0f})",
            f"Tramas perdidas (contador):    {self.lost}",
            f"Bytes descartados (sincronía): {self.junk}",
            f"Tasa de actualización medida:  {rate:.3f} espectros/s (teórica 20)",
            f"Procesamiento por trama ESP32: media {d.get('proc_mean_us', 0) / 1000:.3f} ms, "
            f"máximo {d.get('proc_max_us', 0) / 1000:.3f} ms (presupuesto: 50 ms)",
            f"Tramas enviadas por el ESP32:  {d.get('frames_sent', '?')}",
            f"Descartes ESP32 adq/tx:        {d.get('drop_acq', '?')} / {d.get('drop_tx', '?')}",
            f"Desbordes audio inyectado/ADC: {d.get('inject_overrun', '?')} / {d.get('adc_overrun', '?')}",
        ]
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        self.lbl_cap.setText(f"V5 terminada: {self.lost} perdidas, {rate:.2f} esp/s. "
                             f"Guardado en capturas/{os.path.basename(path)}")

    # ----------------------------------------------------------- capturas ---
    def source_description(self):
        if self.desired_source() == SRC_ADC:
            return "ESP32 ADC (micrófono)"
        if self.cb_kind.currentIndex() == 0:
            return f"PC archivo {self.pc_source.name}"
        s = self.pc_source
        return f"PC generador {getattr(s, 'waveform', '')} {getattr(s, 'freq', 0):.1f}Hz {getattr(s, 'amp_db', 0):.1f}dBFS"

    def capture(self):
        if self.last_db is None:
            self.lbl_cap.setText("Aún no hay espectro que capturar.")
            return
        os.makedirs(CAPTURE_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        png = os.path.join(CAPTURE_DIR, f"captura_{stamp}.png")
        ex = pg.exporters.ImageExporter(self.plot.plotItem)
        ex.parameters()["width"] = 1400
        ex.export(png)
        db = self.last_db
        with open(os.path.join(CAPTURE_DIR, f"captura_{stamp}_espectro.csv"), "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["k", "f_Hz", "dBFS"])
            for k in range(N_BINS):
                w.writerow([k, f"{k * self.df:.4f}", f"{db[k]:.3f}"])
        k = int(np.argmax(db[1:])) + 1
        log = os.path.join(CAPTURE_DIR, "capturas.csv")
        new = not os.path.exists(log)
        d = self.dev_stats
        with open(log, "a", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["fecha", "fuente", "bin_pico", "f_pico_Hz", "nivel_pico_dBFS", "nota", "f0_Hz", "cents",
                            "tramas", "perdidas", "tasa_espectros_s", "proc_media_us", "proc_max_us",
                            "drop_acq", "drop_tx", "inject_overrun", "adc_overrun"])
            n = self.last_note
            rate = (len(self.times) - 1) / (self.times[-1] - self.times[0]) if len(self.times) > 1 else 0
            w.writerow([stamp, self.source_description(), k, f"{k * self.df:.2f}", f"{db[k]:.2f}",
                        n.name_en if n else "", f"{n.f0:.2f}" if n else "", f"{n.cents:.1f}" if n else "",
                        self.frames, self.lost, f"{rate:.2f}", d.get("proc_mean_us", ""), d.get("proc_max_us", ""),
                        d.get("drop_acq", ""), d.get("drop_tx", ""), d.get("inject_overrun", ""), d.get("adc_overrun", "")])
        self.lbl_cap.setText(f"Guardado en capturas/captura_{stamp}.png (+ CSV)")

    def closeEvent(self, e):
        salida_audio.detener()
        self.disconnect_port()
        super().closeEvent(e)


def main():
    app = QtWidgets.QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
