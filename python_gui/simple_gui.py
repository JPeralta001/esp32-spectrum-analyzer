#!/usr/bin/env python3
"""
ESP32 Spectrum Analyzer - Minimal Python GUI (~250 lines)
PyQt6 + pyqtgraph + note detection + piano keyboard
Run: pip install pyqt6 pyqtgraph pyserial numpy && python simple_gui.py
"""

import sys, time, struct, serial, serial.tools.list_ports, threading, queue, numpy as np
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QComboBox, QPushButton, QLabel, QStatusBar, QMessageBox, QSlider, QCheckBox)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QLinearGradient
import pyqtgraph as pg

# ========== NOTE DETECTION ==========
NOTE_NAMES = ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
A4_FREQ = 440.0

def freq_to_note(freq):
    if freq <= 0: return None, 0, 0, False
    midi = 69 + 12 * np.log2(freq / A4_FREQ)
    midi_int = int(round(midi))
    cents = (midi - midi_int) * 100
    name = f"{NOTE_NAMES[midi_int % 12]}{midi_int // 12 - 1}"
    exact = A4_FREQ * 2 ** ((midi_int - 69) / 12)
    return name, exact, cents, abs(cents) <= 10

# ========== SERIAL WORKER ==========
MAGIC, PKT_SPEC, PKT_PEAKS = 0xAA, 0x10, 0x11
CMD_START, CMD_STOP, CMD_PING = 0x01, 0x02, 0x0F

class SerialWorker(QObject):
    spectrum_ready = pyqtSignal(object, object)  # freqs, mags
    peaks_ready = pyqtSignal(list)
    error = pyqtSignal(str)
    connected = pyqtSignal()
    disconnected = pyqtSignal()

    def __init__(self, port, baud=115200):
        super().__init__()
        self.port, self.baud = port, baud
        self.ser = None
        self.running = False
        self.streaming = False

    def start(self):
        try:
            self.ser = serial.Serial(self.port, self.baud, timeout=0.1)
            time.sleep(0.3)
            self.ser.reset_input_buffer()
            self.running = True
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
            self.connected.emit()
        except Exception as e:
            self.error.emit(str(e))

    def stop(self):
        self.running = False
        if self.ser and self.ser.is_open:
            try: self._send(CMD_STOP)
            except: pass
            self.ser.close()
        self.disconnected.emit()

    def start_stream(self):
        if self.ser: self._send(CMD_START); self.streaming = True

    def stop_stream(self):
        if self.ser: self._send(CMD_STOP); self.streaming = False

    def _send(self, cmd, data=b''):
        cs = (cmd + len(data) + sum(data)) & 0xFF
        pkt = bytes([MAGIC, cmd, len(data)&0xFF, len(data)>>8]) + data + bytes([cs])
        self.ser.write(pkt); self.ser.flush()

    def _run(self):
        buf = bytearray()
        while self.running and self.ser and self.ser.is_open:
            try:
                data = self.ser.read(self.ser.in_waiting or 1)
                if not data: continue
                buf.extend(data)
                while len(buf) >= 4:
                    idx = buf.find(MAGIC)
                    if idx < 0: buf.clear(); break
                    if idx > 0: buf = buf[idx:]
                    if len(buf) < 4: break
                    cmd, ln = buf[1], buf[2] | (buf[3] << 8)
                    if len(buf) < 4 + ln + 1: break
                    pkt_data = buf[4:4+ln]
                    rc = buf[4+ln]
                    calc = (cmd + ln + sum(pkt_data)) & 0xFF
                    if calc == rc:
                        if cmd == PKT_SPEC and len(pkt_data) >= 6:
                            sr = pkt_data[0] | (pkt_data[1] << 8)
                            fft_sz = pkt_data[2] | (pkt_data[3] << 8)
                            bins = pkt_data[4] | (pkt_data[5] << 8)
                            mags = np.frombuffer(pkt_data[6:6+bins*4], '<f4')
                            freqs = np.arange(bins) * sr / fft_sz
                            self.spectrum_ready.emit(freqs, mags)
                        elif cmd == PKT_PEAKS and len(pkt_data) >= 1:
                            n = pkt_data[0]
                            peaks = []
                            for i in range(n):
                                fb = struct.unpack('<f', pkt_data[1+i*8:5+i*8])[0]
                                mb = struct.unpack('<f', pkt_data[5+i*8:9+i*8])[0]
                                peaks.append((fb, mb))
                            self.peaks_ready.emit(peaks)
                    buf = buf[4+ln+1:]
            except Exception as e:
                self.error.emit(str(e)); break

# ========== PIANO WIDGET ==========
class PianoWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(140)
        self.setMinimumWidth(600)
        self.note = None
        self.note_color = None
        self.keys = self._build_keys()

    def _build_keys(self):
        keys = []
        # 48 keys: C2 (MIDI 36) to C6 (MIDI 72)
        for midi in range(36, 84):
            is_black = midi % 12 in [1,3,6,8,10]
            keys.append({'midi': midi, 'name': f"{NOTE_NAMES[midi%12]}{midi//12-1}", 'black': is_black})
        return keys

    def set_note(self, name, cents, in_tune):
        self.note = name
        if in_tune: self.note_color = QColor("#00FF00")
        elif abs(cents) <= 20: self.note_color = QColor("#FFFF00")
        elif abs(cents) <= 35: self.note_color = QColor("#FFA500")
        else: self.note_color = QColor("#FF0000")
        self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#0f0f1a"))
        w = self.width(); h = self.height()
        white_keys = [k for k in self.keys if not k['black']]
        wk_w = w / len(white_keys); wk_h = h - 10
        bk_w = wk_w * 0.6; bk_h = wk_h * 0.6
        wx = 5
        for k in self.keys:
            if not k['black']:
                r = self._key_rect(wx, 5, wk_w, wk_h, False)
                self._draw_key(p, r, k, False)
                wx += wk_w
        for k in self.keys:
            if k['black']:
                pos = {1:0, 3:1, 6:2, 8:3, 10:4}.get(k['midi']%12, 0)
                bx = wx - wk_w + int(wk_w*0.7) + pos * wk_w - bk_w/2
                r = self._key_rect(bx, 5, bk_w, bk_h, True)
                self._draw_key(p, r, k, True)

    def _key_rect(self, x, y, w, h, black):
        from PyQt6.QtCore import QRectF
        return QRectF(x, y, w, h)

    def _draw_key(self, p, r, k, black):
        base = QColor("#1a1a1a") if black else QColor("#2a2a4e")
        border = QColor("#000000") if black else QColor("#444466")
        highlight = False
        if self.note and k['name'] == self.note: highlight = True
        if highlight and self.note_color:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, self.note_color.lighter(150)); g.setColorAt(1, self.note_color.darker(150))
            p.setBrush(QBrush(g))
        else:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, base.lighter(120)); g.setColorAt(1, base.darker(120))
            p.setBrush(QBrush(g))
        p.setPen(QPen(border, 1))
        if black: p.drawRoundedRect(r, 3, 3)
        else: p.drawRect(r)
        if highlight:
            p.setPen(QPen(self.note_color, 3))
            if black: p.drawRoundedRect(r.adjusted(1,1,-1,-1), 2, 2)
            else: p.drawRect(r.adjusted(1,1,-1,-1))

# ========== MAIN WINDOW ==========
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ESP32 Spectrum Analyzer")
        self.resize(1200, 700)
        self.worker = None
        self.freqs = None
        self.mags = None
        self.peaks = []
        self.detected_note = None
        self._build_ui()
        self._setup_plot()
        self.timer = QTimer(); self.timer.timeout.connect(self._refresh); self.timer.start(30)

    def _build_ui(self):
        cw = QWidget(); self.setCentralWidget(cw)
        lay = QVBoxLayout(cw); lay.setContentsMargins(5,5,5,5); lay.setSpacing(5)

        # Toolbar
        tb = QHBoxLayout()
        self.port_combo = QComboBox(); self.port_combo.setMinimumWidth(150)
        self._refresh_ports()
        tb.addWidget(QLabel("Port:")); tb.addWidget(self.port_combo)
        tb.addWidget(QPushButton("🔄", clicked=self._refresh_ports))
        self.conn_btn = QPushButton("Connect", clicked=self._toggle_conn); tb.addWidget(self.conn_btn)
        self.conn_status = QLabel("● Disconnected"); self.conn_status.setStyleSheet("color:red;font-weight:bold"); tb.addWidget(self.conn_status)
        tb.addSpacing(20)
        self.stream_btn = QPushButton("▶ Start", clicked=self._toggle_stream); self.stream_btn.setEnabled(False); tb.addWidget(self.stream_btn)
        tb.addWidget(QPushButton("🎯 Calibrate", clicked=lambda: self.worker and self.worker._send(0x05)))
        tb.addSpacing(20)
        tb.addWidget(QLabel("Gain:"))
        self.gain_slider = QSlider(Qt.Orientation.Horizontal); self.gain_slider.setRange(-20,20); self.gain_slider.setValue(0); self.gain_slider.setFixedWidth(120); tb.addWidget(self.gain_slider)
        self.gain_label = QLabel("0 dB"); tb.addWidget(self.gain_label)
        self.gain_slider.valueChanged.connect(lambda v: (self.gain_label.setText(f"{v:+d} dB"), self.worker and self.worker._send(0x03, f'{{"gain_db":{v}}}'.encode())))
        tb.addSpacing(20)
        self.note_check = QCheckBox("Note Detection"); self.note_check.setChecked(True); tb.addWidget(self.note_check)
        tb.addStretch()
        lay.addLayout(tb)

        # Plot
        self.plot = pg.PlotWidget()
        self.plot.setBackground('#0f0f1a')
        self.plot.showGrid(x=True, y=True, alpha=0.3)
        self.plot.setLabel('bottom', 'Frequency', 'Hz')
        self.plot.setLabel('left', 'Magnitude', 'dB')
        self.plot.setXRange(20, 8000); self.plot.setYRange(-80, 0)
        self.plot.getPlotItem().getViewBox().setMouseEnabled(x=False, y=False)
        self.bars = pg.BarGraphItem(x=[], height=[], width=1, brush='#00D9FF')
        self.plot.addItem(self.bars)
        self.peak_scatter = pg.ScatterPlotItem(size=10, pen='#FF0000', brush='#FF0000')
        self.plot.addItem(self.peak_scatter)
        self.peak_labels = []
        lay.addWidget(self.plot, 3)

        # Piano
        self.piano = PianoWidget()
        lay.addWidget(self.piano, 1)

        # Status bar
        sb = QStatusBar(); self.setStatusBar(sb)
        self.fps_lbl = QLabel("FPS: 0"); sb.addPermanentWidget(self.fps_lbl)
        self.note_lbl = QLabel("No note"); sb.addPermanentWidget(self.note_lbl)

    def _setup_plot(self):
        pass  # done in _build_ui

    def _refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()
                 if any(x in p.hwid.upper() for x in ['10C4','1A86','303A','CP210','CH340','ESP32'])]
        if not ports: ports = [p.device for p in serial.tools.list_ports.comports()]
        cur = self.port_combo.currentText()
        self.port_combo.clear(); self.port_combo.addItems(ports)
        if cur in ports: self.port_combo.setCurrentText(cur)

    def _toggle_conn(self):
        if self.worker and self.worker.running:
            self.worker.stop(); self.worker = None
        else:
            port = self.port_combo.currentText()
            if not port: QMessageBox.warning(self, "Error", "Select a port"); return
            self.worker = SerialWorker(port)
            self.worker.spectrum_ready.connect(self._on_spectrum)
            self.worker.peaks_ready.connect(self._on_peaks)
            self.worker.error.connect(lambda e: self.statusBar().showMessage(f"Error: {e}", 5000))
            self.worker.connected.connect(self._on_conn)
            self.worker.disconnected.connect(self._on_disc)
            self.worker.start()

    def _on_conn(self):
        self.conn_btn.setText("Disconnect")
        self.conn_status.setText("● Connected"); self.conn_status.setStyleSheet("color:#00FF00;font-weight:bold")
        self.stream_btn.setEnabled(True)

    def _on_disc(self):
        self.conn_btn.setText("Connect")
        self.conn_status.setText("● Disconnected"); self.conn_status.setStyleSheet("color:red;font-weight:bold")
        self.stream_btn.setText("▶ Start"); self.stream_btn.setEnabled(False)

    def _toggle_stream(self):
        if not self.worker: return
        if self.worker.streaming:
            self.worker.stop_stream(); self.stream_btn.setText("▶ Start")
        else:
            self.worker.start_stream(); self.stream_btn.setText("⏹ Stop")

    def _on_spectrum(self, freqs, mags):
        self.freqs, self.mags = freqs, mags

    def _on_peaks(self, peaks):
        self.peaks = peaks
        if self.note_check.isChecked() and peaks:
            # Strongest peak
            best = max(peaks, key=lambda p: p[1])
            if best[1] > -40:
                name, exact, cents, in_tune = freq_to_note(best[0])
                self.detected_note = (name, exact, cents, in_tune)
                self.piano.set_note(name, cents, in_tune)
                color = "#00FF00" if in_tune else ("#FFFF00" if abs(cents)<=20 else "#FFA500" if abs(cents)<=35 else "#FF0000")
                self.note_lbl.setText(f"♪ {name} ({best[0]:.1f}Hz) {cents:+.0f}¢ {'✓' if in_tune else '✗'}")
                self.note_lbl.setStyleSheet(f"color:{color};font-weight:bold;font-family:monospace")

    def _refresh(self):
        if self.freqs is not None and self.mags is not None:
            # Color bars by magnitude
            norm = np.clip((self.mags + 80) / 80, 0, 1)
            colors = []
            for n in norm:
                if n < 0.25: c = (0, int(n*4*255), 255)
                elif n < 0.5: c = (0, 255, int((1-(n-0.25)*4)*255))
                elif n < 0.75: c = (int((n-0.5)*4*255), 255, 0)
                else: c = (255, int((1-(n-0.75)*4)*255), 0)
                colors.append(pg.mkColor(*c))
            self.bars.setOpts(x=self.freqs, height=self.mags, width=(self.freqs[1]-self.freqs[0])*0.9 if len(self.freqs)>1 else 15, brushes=colors)

            # Peaks
            if self.peaks:
                px, py = zip(*self.peaks)
                pcolors = []
                for f, m in self.peaks:
                    if self.detected_note and abs(f - self.detected_note[1]) < 2:
                        c = self.note_lbl.styleSheet().split("color:")[1].split(";")[0] if "color:" in self.note_lbl.styleSheet() else "#FF0000"
                        pcolors.append(c)
                    else:
                        pcolors.append('#FF0000')
                self.peak_scatter.setData(px, py, brush=pcolors, pen='#FFFFFF')

                # Update labels
                for lbl in self.peak_labels: self.plot.removeItem(lbl)
                self.peak_labels.clear()
                for f, m in self.peaks[:6]:
                    name, exact, cents, in_tune = freq_to_note(f)
                    txt = pg.TextItem(f"{name}\n{f:.0f}Hz\n{cents:+.0f}¢", color='#FFF', anchor=(0.5,1.2),
                                     border='#000', fill='#000C')
                    txt.setPos(f, m); txt.setFont(QFont('Arial', 8))
                    self.plot.addItem(txt); self.peak_labels.append(txt)

        # FPS
        self.fps_lbl.setText(f"FPS: {getattr(self, '_fps', 0)}")
        self._frame_count = getattr(self, '_frame_count', 0) + 1
        if not hasattr(self, '_fps_time'): self._fps_time = time.time()
        if time.time() - self._fps_time >= 1:
            self._fps = self._frame_count; self._frame_count = 0; self._fps_time = time.time()

    def closeEvent(self, e):
        if self.worker: self.worker.stop()
        e.accept()

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    pal = app.palette()
    pal.setColor(pal.ColorRole.Window, QColor("#1a1a2e"))
    pal.setColor(pal.ColorRole.WindowText, QColor("#eeeeee"))
    pal.setColor(pal.ColorRole.Base, QColor("#0f0f1a"))
    pal.setColor(pal.ColorRole.Button, QColor("#16213e"))
    app.setPalette(pal)
    w = MainWindow(); w.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()