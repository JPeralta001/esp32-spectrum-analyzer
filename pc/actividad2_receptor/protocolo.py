"""
protocol.py - Protocolo binario de la Práctica 2 (lado PC), sin dependencias de Qt.

ESP32 -> PC
    Tabla 3:  AA 55 | frame_id u16 | N_BINS u16 | q[0..N_BINS-1]          (1030 bytes)
    Extensión (estadísticas, V5):  AA 56 | 9 x u32 | checksum(suma 36 B)   (39 bytes)
    Extensión (osciloscopio, diagnóstico; solo si se pide con CMD_SCOPE):
        AA 57 | seq u16 | n u16 | cal_mV[5] u16 | x[0..n-1] u16 | checksum   (2065 bytes)
PC -> ESP32
    A5 5A | cmd | len u16 | payload | checksum((cmd+len_lo+len_hi+sum(payload)) & 0xFF)

Todos los campos de 16/32 bits son little-endian.
"""
import struct
import numpy as np

# ---- Parámetros del sistema (deben coincidir con src/dsp.h) -----------------
FS = 16000
N_FFT = 2048
N_BINS = N_FFT // 2          # 1024
DF = FS / N_FFT              # 7.8125 Hz
D_MIN, D_MAX = -120.0, 0.0   # dBFS: -120 -> 0, 0 -> 255
FRAME_BYTES = 6 + N_BINS     # 1030
STATS_BYTES = 2 + 36 + 1     # 39
SCOPE_N = 1024
SCOPE_BYTES = 2 + 4 + 10 + 2 * SCOPE_N + 1   # 2065
CAL_CODES = (0, 1024, 2048, 3072, 4095)

SYNC_SPEC = b"\xAA\x55"
SYNC_STATS_B1 = 0x56
SYNC_SCOPE_B1 = 0x57

CMD_START, CMD_STOP, CMD_RESET_STATS = 0x01, 0x02, 0x03
CMD_SET_SOURCE, CMD_SCOPE, CMD_SET_FS, CMD_SAMPLES = 0x10, 0x11, 0x12, 0x20
# EXTRA (demostración de Nyquist): rango de fs que acepta el firmware [Hz].
FS_MIN, FS_MAX = 1000, 40000
SRC_ADC, SRC_PC = 0, 1

STATS_FIELDS = ("uptime_ms", "frames_sent", "proc_mean_us", "proc_max_us",
                "drop_acq", "drop_tx", "inject_overrun", "adc_overrun", "flags")


def freq_axis(fs: float = FS) -> np.ndarray:
    """Frecuencia [Hz] de cada bin: f_k = k * fs / N  (Ec. 4)."""
    return np.arange(N_BINS) * (fs / N_FFT)


def dequantize(q: np.ndarray) -> np.ndarray:
    """[PDF 5.2 c] Ec. (11), inversa de la Ec. (9): X_dB = -120 + q * 120/255.

    D_MIN y D_MAX deben ser idénticos a los del firmware (dsp.h); si no, el espectro
    se vería desplazado o comprimido en el eje vertical.
    """
    return D_MIN + q.astype(np.float32) * np.float32((D_MAX - D_MIN) / 255.0)


def build_command(cmd: int, payload: bytes = b"") -> bytes:
    hdr = bytes([cmd, len(payload) & 0xFF, len(payload) >> 8])
    chk = sum(hdr + payload) & 0xFF
    return b"\xA5\x5A" + hdr + payload + bytes([chk])


def build_set_fs_command(fs: int) -> bytes:
    """EXTRA: pide al ESP32 muestrear a `fs` Hz (u32 little-endian)."""
    return build_command(CMD_SET_FS, struct.pack("<I", int(fs)))


# El firmware acepta como máximo 1100 bytes de datos por comando (RX_MAX_PAYLOAD en main.cpp).
# 512 muestras = 1024 bytes caben con margen.
MAX_SAMPLES_PER_COMMAND = 512


def build_samples_commands(codes: np.ndarray) -> list:
    """EXTRA: empaqueta códigos de ADC (0..4095) en uint16 little-endian, en uno o más
    comandos de hasta MAX_SAMPLES_PER_COMMAND muestras cada uno."""
    data = codes.astype("<u2")
    return [build_command(CMD_SAMPLES, data[i:i + MAX_SAMPLES_PER_COMMAND].tobytes())
            for i in range(0, len(data), MAX_SAMPLES_PER_COMMAND)]


# --- Constructores del lado ESP32 (se usan solo en pruebas / simulación) -----
def build_spec_frame(seq: int, q: np.ndarray) -> bytes:
    return SYNC_SPEC + struct.pack("<HH", seq & 0xFFFF, N_BINS) + q.astype(np.uint8).tobytes()


def codes_to_volts(codes: np.ndarray, cal_mv) -> np.ndarray:
    """Códigos del ADC -> voltios, interpolando la tabla de calibración que manda el ESP32."""
    return np.interp(codes.astype(np.float64), CAL_CODES, np.asarray(cal_mv, dtype=np.float64)) / 1000.0


def build_scope_packet(seq: int, x: np.ndarray, cal_mv=(0, 775, 1550, 2325, 3100)) -> bytes:
    body = struct.pack("<HH5H", seq & 0xFFFF, len(x), *cal_mv) + x.astype("<u2").tobytes()
    return SYNC_SPEC[:1] + bytes([SYNC_SCOPE_B1]) + body + bytes([sum(body) & 0xFF])


def build_stats_packet(values) -> bytes:
    payload = struct.pack("<9I", *values)
    return b"\xAA\x56" + payload + bytes([sum(payload) & 0xFF])


class FrameParser:
    """
    Receptor con resincronización. Alimentar con feed(bytes) -> lista de eventos:
        ("frame", seq, q[1024] uint8, lost_now)
        ("stats", dict)
        ("scope", seq, x[1024] uint16, cal_mV[5])
    Contadores: frames, lost (tramas perdidas según el contador), junk (bytes
    descartados mientras se buscaba la sincronía).
    """

    def __init__(self):
        self.buf = bytearray()
        self.last_seq = None
        self.frames = 0
        self.lost = 0
        self.junk = 0

    def reset_counters(self):
        self.last_seq = None
        self.frames = 0
        self.lost = 0
        self.junk = 0

    def feed(self, data: bytes):
        self.buf += data
        out = []
        buf = self.buf
        # [PDF 5.2 a] SINCRONÍA. El puerto serie entrega un flujo de bytes sin separadores:
        # los datos pueden llegar partidos en cualquier punto o empezar a media trama.
        # Se acumulan en `buf` y se busca 0xAA; el byte siguiente dice qué paquete es.
        # Si algo no cuadra (N_BINS raro, checksum malo) se descarta UN byte y se busca
        # de nuevo: así una falsa sincronía (un 0xAA 0x55 dentro de los datos) no
        # desalinea el receptor, y se recupera solo tras cualquier error.
        while True:
            i = buf.find(0xAA)                     # buscar inicio de sincronía
            if i < 0:
                self.junk += len(buf)
                buf.clear()
                break
            if i > 0:
                self.junk += i
                del buf[:i]
            if len(buf) < 2:
                break
            b1 = buf[1]
            if b1 == 0x55:                         # --- trama de espectro ---
                if len(buf) < 6:
                    break
                seq, nbins = struct.unpack_from("<HH", buf, 2)
                if nbins != N_BINS:                # [5.2 b] N_BINS inválido: falsa sincronía
                    self.junk += 1
                    del buf[:1]
                    continue
                if len(buf) < FRAME_BYTES:
                    break
                q = np.frombuffer(bytes(buf[6:FRAME_BYTES]), dtype=np.uint8).copy()
                del buf[:FRAME_BYTES]
                out.append(("frame", seq, q, self._track(seq)))
            elif b1 == SYNC_STATS_B1:              # --- estadísticas ---
                if len(buf) < STATS_BYTES:
                    break
                payload = bytes(buf[2:38])
                if (sum(payload) & 0xFF) != buf[38]:
                    self.junk += 1
                    del buf[:1]
                    continue
                vals = struct.unpack("<9I", payload)
                del buf[:STATS_BYTES]
                out.append(("stats", dict(zip(STATS_FIELDS, vals))))
            elif b1 == SYNC_SCOPE_B1:              # --- osciloscopio ---
                if len(buf) < 6:
                    break
                seq, n = struct.unpack_from("<HH", buf, 2)
                if n != SCOPE_N:
                    self.junk += 1
                    del buf[:1]
                    continue
                if len(buf) < SCOPE_BYTES:
                    break
                body = bytes(buf[2:SCOPE_BYTES - 1])
                if (sum(body) & 0xFF) != buf[SCOPE_BYTES - 1]:
                    self.junk += 1
                    del buf[:1]
                    continue
                cal = struct.unpack_from("<5H", body, 4)
                x = np.frombuffer(body[14:], dtype="<u2").copy()
                del buf[:SCOPE_BYTES]
                out.append(("scope", seq, x, cal))
            else:
                self.junk += 1
                del buf[:1]
        return out

    def _track(self, seq: int) -> int:
        """[PDF 5.2 b] Detecta tramas perdidas con el contador de 16 bits.

        Si llega la trama 41 después de la 38, se perdieron 41 − 38 − 1 = 2. La resta se hace
        módulo 2^16 (& 0xFFFF) para que funcione cuando el contador da la vuelta (65535 -> 0).
        Saltos "hacia atrás" (≥ 0x8000) se toman como reinicio del ESP32, no como pérdidas.
        """
        lost_now = 0
        if self.last_seq is not None:
            diff = (seq - self.last_seq) & 0xFFFF
            if 1 < diff < 0x8000:
                lost_now = diff - 1
        self.last_seq = seq
        self.lost += lost_now
        self.frames += 1
        return lost_now
