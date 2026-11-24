// Prueba en la PC de src/dsp.h (el MISMO código que corre en el ESP32).
// Lee tramas de N uint16 (little-endian) por stdin y escribe N_BINS bytes por trama en stdout.
#include <cstdio>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
#include "../src/dsp.h"

static dsp::SpectrumEngine engine;

int main() {
#ifdef _WIN32
    // En Windows stdin/stdout abren en modo TEXTO: 0x1A corta la lectura y 0x0A se
    // convierte en 0x0D 0x0A. Los datos son binarios, así que se fuerza modo binario.
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    engine.init();
    static uint16_t x[dsp::N];
    static uint8_t  q[dsp::N_BINS];
    while (fread(x, sizeof(uint16_t), dsp::N, stdin) == (size_t)dsp::N) {
        engine.process(x, q);
        fwrite(q, 1, dsp::N_BINS, stdout);
    }
    return 0;
}
