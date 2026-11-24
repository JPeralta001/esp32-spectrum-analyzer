#!/usr/bin/env python3
"""
receptor_basico.py - ACTIVIDAD 2 (sección 5.2 del PDF), versión mínima y autocontenida.

Hace SOLO lo que pide la actividad, sin extras:
  a) abre el puerto serie y sincroniza buscando la secuencia 0xAA 0x55;
  b) valida el campo N_BINS y detecta tramas perdidas a partir del contador;
  c) convierte los bytes a dB con la transformación inversa (Ec. 11 del PDF);
  d) grafica en tiempo real el espectro en dB contra la frecuencia en Hz, eje Y fijo [-120, 0] dB;
  e) muestra la frecuencia del pico máximo.

No envía ningún comando al ESP32: el firmware transmite las tramas de la Tabla 3 desde que
arranca. (La GUI completa, ../analizador.py, hace lo mismo y además los extras.)

Uso:   py receptor_basico.py COM6
"""
import struct
import sys

import numpy as np
import pyqtgraph as pg
import serial
from PyQt6 import QtCore, QtWidgets

# ---- Parámetros: DEBEN coincidir con el firmware (src/dsp.h) ------------------
FS = 16000                      # frecuencia de muestreo [Hz]
N = 2048                        # tamaño de la FFT
N_BINS = N // 2                 # 1024 bins transmitidos
DF = FS / N                     # resolución: 7.8125 Hz por bin
D_MIN, D_MAX = -120.0, 0.0      # rango de la cuantificación en dB
HEADER = 6                      # 0xAA 0x55 | contador u16 | N_BINS u16
FRAME = HEADER + N_BINS         # 1030 bytes por trama (Tabla 3)


class Receptor:
    """Convierte el flujo de bytes del puerto en tramas válidas."""

    def __init__(self):
        self.buf = bytearray()     # bytes recibidos que aún no forman una trama completa
        self.ultimo = None         # último número de trama recibido
        self.recibidas = 0
        self.perdidas = 0

    def alimentar(self, datos: bytes):
        """Agrega bytes nuevos y devuelve la lista de tramas completas q[0..1023]."""
        self.buf += datos
        tramas = []
        while True:
            # (a) SINCRONÍA: buscar 0xAA 0x55. Todo lo anterior es basura (p. ej. una trama
            #     cortada porque abrimos el puerto a la mitad) y se descarta.
            i = self.buf.find(b"\xAA\x55")
            if i < 0:
                del self.buf[:-1]          # conservar el último byte por si es un 0xAA
                break
            del self.buf[:i]
            if len(self.buf) < HEADER:
                break                      # falta la cabecera: esperar más bytes
            # Campos de 16 bits en little-endian ("<H"): contador y N_BINS
            contador, n_bins = struct.unpack_from("<HH", self.buf, 2)
            # (b) VALIDAR N_BINS: si no es 1024, ese 0xAA 0x55 era parte de los datos
            #     (falsa sincronía). Se salta 1 byte y se vuelve a buscar.
            if n_bins != N_BINS:
                del self.buf[:1]
                continue
            if len(self.buf) < FRAME:
                break                      # trama incompleta: esperar más bytes
            q = np.frombuffer(bytes(self.buf[HEADER:FRAME]), dtype=np.uint8)
            del self.buf[:FRAME]
            # (b) TRAMAS PERDIDAS: el contador debe aumentar de 1 en 1. Si llega la 41
            #     después de la 38, se perdieron 2. "& 0xFFFF" maneja el paso de 65535 a 0.
            if self.ultimo is not None:
                salto = (contador - self.ultimo) & 0xFFFF
                if 1 < salto < 0x8000:
                    self.perdidas += salto - 1
            self.ultimo = contador
            self.recibidas += 1
            tramas.append(q)
        return tramas


def bytes_a_db(q: np.ndarray) -> np.ndarray:
    """(c) Ec. (11) del PDF: X_dB = D_min + q·(D_max − D_min)/255 = −120 + q·120/255."""
    return D_MIN + q.astype(np.float64) * (D_MAX - D_MIN) / 255.0


def main():
    puerto = sys.argv[1] if len(sys.argv) > 1 else "COM6"
    ser = serial.Serial(puerto, 921600, timeout=0)          # (a) abrir el puerto (no bloqueante)
    rx = Receptor()
    f = np.arange(N_BINS) * DF                              # eje de frecuencia: f_k = k·fs/N (Ec. 4)

    app = QtWidgets.QApplication(sys.argv)
    win = pg.PlotWidget(title=f"Receptor básico - {puerto}")
    win.setLabel("bottom", "Frecuencia", units="Hz")
    win.setLabel("left", "Magnitud", units="dBFS")
    win.setYRange(D_MIN, D_MAX, padding=0)                  # (d) eje vertical FIJO en [-120, 0]
    win.setXRange(0, FS / 2, padding=0)
    win.showGrid(x=True, y=True, alpha=0.3)
    curva = win.plot(f, np.full(N_BINS, D_MIN))
    texto = pg.TextItem(anchor=(0, 0))
    texto.setPos(100, -2)
    win.addItem(texto)
    win.resize(1000, 550)
    win.show()

    def actualizar():
        tramas = rx.alimentar(ser.read(ser.in_waiting or 1))
        if not tramas:
            return
        db = bytes_a_db(tramas[-1])                          # (c) bytes -> dB (se dibuja la más reciente)
        curva.setData(f, db)                                 # (d) gráfica en tiempo real
        k = int(np.argmax(db[1:])) + 1                       # (e) pico máximo; el bin 0 no tiene
        texto.setText(                                       #     significado físico tras quitar la DC
            f"Pico máximo: {k * DF:.1f} Hz (bin k = {k}, {db[k]:.1f} dBFS)    "
            f"Tramas: {rx.recibidas}   Perdidas: {rx.perdidas}")

    timer = QtCore.QTimer()
    timer.timeout.connect(actualizar)
    timer.start(10)                                          # revisa el puerto cada 10 ms
    app.exec()
    ser.close()


if __name__ == "__main__":
    main()
