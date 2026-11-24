# Extra B: detección de notas y piano

Código: [pc/extra_b_notas/detector_notas.py](../pc/extra_b_notas/detector_notas.py) (comentado paso a paso).


Todo ocurre en la PC (`detector_notas.py`), a partir de los 1024 bytes ya recibidos (resolución Δf = 7.8125 Hz). Cada espectro pasa por estos pasos:

1. **Picos.** Se buscan máximos locales (mayores que sus 2 vecinos a cada lado) por encima de un umbral = `max(umbral de la GUI, mediana del espectro + 18 dB)`. Así el ruido de fondo no genera notas.
2. **Precisión mejor que Δf.** Ninguna nota cae exactamente en un bin (Tabla 4) y 1 bin ≈ 26 cents a 523 Hz, demasiado grueso. Con los dB del pico y sus dos vecinos se ajusta una parábola y se toma su vértice: `δ = ½(a − c)/(a − 2b + c)`, `f = (k + δ)·Δf`. Con la ventana de Hann el error queda en pocos cents.
3. **Resolución suficiente.** La separación mínima de la octava 5 es 31.1 Hz ≈ 4 bins (Do5–Do♯5). El lóbulo principal de Hann mide ±2 bins hasta el primer nulo, de modo que dos notas vecinas se distinguen, y como solo se busca **una** nota a la vez (monofónico), la interpolación basta para decidir a qué nota pertenece cada pico.
4. **El pico más alto no siempre es la fundamental.** Se prueban como candidatas a fundamental `f, f/2, f/3, f/4` de los 5 picos más altos. Cada candidata recibe una puntuación:

   `puntuación = Σ peso_h · A(h·f0)  −  0.7 · Σ A(picos que no son múltiplos de f0)`

   con pesos 1.0, 0.8, 0.6, 0.5, 0.4, 0.3 para h = 1..6 y tolerancia de ±12 Hz. El primer término premia lo que la candidata **explica**; el segundo castiga lo que **no explica**. Gana la de mayor puntuación. Una candidata sin fundamental necesita al menos 2 armónicos presentes, así un tono puro no se confunde con su subarmónico.
   * *2.ª armónica más fuerte que la fundamental:* la candidata correcta suma fundamental + 2.ª + 3.ª armónica y gana.
   * *Fundamental ausente* (bocinas pequeñas, que casi no reproducen graves): con La3 (220 Hz) llegaron solo 440, 660, 880 y 1100 Hz. La candidata 440 Hz explica 440 y 880, pero deja 660 y 1100 sin explicar y se penaliza; 220 Hz explica los cuatro y gana. **Sin esta penalización, el detector daba una octava de más**: era el error observado en la placa.
5. **Nota temperada.** `n = 69 + 12·log2(f0/440)`, nota = `round(n)`, desviación = `100·(n − round(n))` cents (La4 ajustable en la GUI).
6. **Estabilidad.** Votación sobre las últimas 7 tramas: la nota se muestra cuando aparece en ≥ 4 de ellas. Tiempo de respuesta medido ≈ 0.18 s (el requisito es < 1 s).

**Piano.** 49 teclas, de Do2 (C2) a Do6 (C6); la octava 5 incluye de Do5 a Si5. La tecla de la nota detectada se ilumina con el color de su afinación:

| Color | Desviación |
|---|---|
| 🟢 verde | ±10 ¢ (afinada) |
| 🟡 amarillo | ±20 ¢ (cerca) |
| 🟠 naranja | ±35 ¢ (desafinada) |
| 🔴 rojo | > 35 ¢ (muy desafinada) |

Debajo del nombre de la nota (Do5 / C5) se muestran la frecuencia fundamental estimada, los cents y el nivel, junto con un medidor de afinación.

**Resultados con la placa real** (audio por la bocina de la laptop → micrófono electret → ESP32; grabaciones guardadas en `tests/datos_reales/` y reevaluadas en cada `test_pipeline.py`): **octava 5 en orden aleatorio 12/12**, respuesta ≤ 0.57 s; barrido de Do3 a Do6 37/37. La octava 2 (65–123 Hz) no se detecta porque la bocina de la laptop no reproduce esas frecuencias: solo llega, a veces, la 3.ª armónica aislada, y con un solo pico es imposible distinguir Sol2 de Re4. Con un instrumento real o una bocina con graves sí llega la información.

**Resultados en pruebas sin hardware** (`tests/test_pipeline.py`, firmware replicado en NumPy): 12/12 notas de la octava 5 en orden aleatorio con timbre de piano, 12/12 con 2.ª armónica dominante, 49/49 teclas del barrido C2–C6, error de afinación ≤ 1 ¢ en el audio desafinado y 0 falsos positivos con ruido blanco. Con el micrófono real (ruido de sala, armónicos de un instrumento real) puede ser necesario ajustar el umbral de la GUI.

