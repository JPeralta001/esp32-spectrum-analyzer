# Extra A: etapa analógica (micrófono electret)

> No es parte de la actividad principal: son los +5 puntos del Extra A.


| Señal | ESP32 clásico (DevKit) | ESP32-S3 |
|---|---|---|
| Salida del acondicionamiento (`Vout`) | **GPIO34** (ADC1_CH6) | GPIO4 (ADC1_CH3) |
| GND | GND | GND |
| VCC del op-amp | 3V3 | 3V3 |

## Conexión del micrófono electret (Extra A)

```
3V3 ──[R_mic 2.2 kΩ]──┬── (+) cápsula electret (–) ── GND
                      │
                      └──‖ C1 10 µF ──[Rg1 4.7 kΩ]──► (–) U1   (Rf1 100 kΩ de la salida de U1 a su entrada –)
3V3 ──[Rbias1 100 kΩ]──┬──[Rbias2 100 kΩ]── GND
                       └──► (+) U1                  (polarización a VCC/2 = 1.65 V)
U1 ──[Rsk1 4.7 kΩ]──┬──[Rsk2 4.7 kΩ]──┬──► (+) U2 ;  U2 seguidor (salida → entrada –)
                    └── Csk1 22 nF ── salida U2      └── Csk2 10 nF ── GND
Salida de U2 (Vout) ──► GPIO34 (ESP32) / GPIO4 (ESP32-S3)
```

* **R_mic** (2.2–4.7 kΩ) alimenta el FET interno de la cápsula; el esquemático del PDF no la dibuja pero sin ella el electret no da señal. Respeta la polaridad: la terminal unida a la carcasa es GND.
* Ganancia del preamplificador: −Rf1/Rg1 = −100 k/4.7 k ≈ **−21.3 (26.6 dB)**. **Es poca para música a distancia**: un electret típico (−44 dBV/Pa) frente a un celular a 30 cm (≈ 70 dB SPL) da ≈ 0.4 mV → ≈ 9 mV a la salida, casi invisible para el ADC. Para el Extra B usa **Rf1 = 470 kΩ – 1 MΩ** (ganancia 100–210). Si el osciloscopio muestra recorte, bájala.
* Op-amp rail-to-rail de 3.3 V (MCP6002 contiene U1 y U2 en un solo chip). Pon un capacitor de 100 nF entre 3V3 y GND junto al op-amp.
* Antes de conectar a la placa, mide Vout: debe estar en ≈ 1.65 V sin sonido. Sin multímetro, usa el procedimiento de abajo.
* **GND del circuito y GND del ESP32 deben estar unidos**, y el op-amp se alimenta del pin 3V3 del ESP32. En el MCP6002: pin 8 = VDD (3V3), pin 4 = VSS (GND); U1 = pines 1-2-3, U2 = pines 5-6-7.

## Ruido medido y por qué hay que subir la ganancia

Mediciones con la placa real (micrófono conectado, música de fondo, tono de 1 kHz por la bocina de la PC):

* Ruido en GPIO34: σ ≈ 18–22 cuentas (≈ 15–18 mV RMS) → **piso de ≈ −65 dB por bin, plano de 0 a 8 kHz** (nivel total ≈ −37 dBFS).
* Como el piso es plano por encima de 3 kHz, el filtro Sallen-Key no lo está recortando: **el ruido nace en el ADC del ESP32** (después del filtro), no en el micrófono ni en la alimentación. Por eso un capacitor en los rieles de la protoboard no cambia nada.
* Con la ganancia del esquemático (×21), el tono de 1 kHz llegó a solo −57 a −60 dBFS (7–8 dB sobre el piso).
* Sobremuestrear el ADC (128/256 kHz con promedio de 8/16) bajó el piso ~9 dB, pero el ADC perdió ~6 dB de señal a esas velocidades: la SNR solo mejoró ~2 dB, así que se dejó 32 kHz × 2.

**Conclusión:** la única forma efectiva de mejorar la SNR es **amplificar más antes del ADC**, porque el ruido del ADC no crece con la ganancia analógica. Con Rf1 = 1 MΩ (+20 dB) el mismo tono subiría a ≈ −38 dBFS, ≈ 27 dB sobre el piso.

Al subir la ganancia, **pon un capacitor de 10 µF de la entrada + de U1 (unión Rbias1–Rbias2) a GND**. Esa entrada recibe la mitad del ruido de los 3.3 V, y el op-amp lo amplifica por (1 + Rf1/Rg1): ×22 con 100 kΩ, pero ×214 con 1 MΩ. Ese es el capacitor que filtra la alimentación de verdad, no el de los rieles.

## Diagnóstico sin osciloscopio ni multímetro (el ESP32 es el instrumento)

En la GUI, caja **«Diagnóstico del circuito»**:
* **Nivel (20/s)**: barra que se mueve con cada espectro. Si aplaudes o golpeas el micrófono y la barra no salta, la señal no llega.
* **Osciloscopio + voltímetro (GPIO34)**: al activarlo, el ESP32 manda también la forma de onda cruda del ADC (5 veces por segundo, 64 ms cada una, calibrada con el eFuse de fábrica). Aparece un osciloscopio bajo el espectro y se muestran el **DC** (voltímetro), el **Vpp**, el mínimo y el máximo, con un **mensaje de diagnóstico** en color (verde OK, amarillo aviso, rojo error).

Procedimiento (fuente = «ADC del ESP32», osciloscopio activado, ▶ Iniciar):

1. **¿El ADC del ESP32 funciona?** Desconecta GPIO34 del circuito y conéctalo con un cable:
   * a **GND** → DC ≈ 0.00 V (mensaje «lee 0 V»);
   * a **3V3** → DC ≥ 3.1 V (mensaje «lee el máximo»);
   * suelto y **tocándolo con el dedo** → onda de 60 Hz en el osciloscopio (es el zumbido de la red que capta tu cuerpo).
   
   Si esto no pasa, el cable no está en GPIO34 (en algunas placas se rotula «D34»).
2. **Usa el cable de GPIO34 como punta de prueba** en cada punto del circuito (alimentado por el 3V3 del ESP32, GND común; todos estos puntos están entre 0 y 3.3 V, así que es seguro):

   | Punto | Valor esperado | Si no |
   |---|---|---|
   | Unión Rbias1–Rbias2 (entrada + de U1) | ≈ 1.65 V | Resistencias mal puestas o sin 3V3/GND |
   | Unión R_mic–cápsula (+ del electret) | ≈ 1–2.5 V | 3.3 V → cápsula abierta o al revés; ≈ 0 V → en corto o al revés |
   | Entrada − de U1 | ≈ 1.65 V | Op-amp sin alimentación o mal orientado |
   | Salida de U1 (pin 1) | ≈ 1.65 V y el Vpp sube al aplaudir | 0 V o 3.3 V → saturado: revisa entrada + y Rf1 |
   | Salida de U2 (pin 7) = Vout | ≈ 1.65 V y el Vpp sube al aplaudir | Revisa el Sallen-Key (Rsk1, Rsk2, Csk1, Csk2) |

   El **primer punto que falla** es donde está el problema.
3. **Señal**: con todo en ≈ 1.65 V, silba cerca del micrófono. Debe aparecer un pico claro entre 1 y 3 kHz en el espectro y el Vpp debe pasar de decenas a cientos de mV. Si sube muy poco, aumenta Rf1 (ver arriba).

> Comprobación del instrumento: con la fuente «Audio inyectado por USB» el osciloscopio muestra el audio inyectado (p. ej. el seno del generador), así verificas que el osciloscopio y el voltímetro funcionan antes de medir el circuito.

* La salida del preamplificador debe quedar centrada en VCC/2 y dentro de 0.2–3.0 V (ver *Precaución* del PDF). El firmware resta la media de cada trama, así que el nivel de DC exacto no importa.
* Sin etapa analógica puedes probar el ADC con un divisor de 3.3 V, pero **sin el filtro antialiasing** cualquier ruido > 8 kHz se doblará sobre el espectro.
* Con los valores del esquemático (Rsk = 4.7 kΩ, Csk1 = 22 nF, Csk2 = 10 nF) el Sallen-Key tiene fc ≈ 2.3 kHz y Q ≈ 0.74; el PDF pide «cercana a 3 kHz». Si lo quieres más cerca, 18 nF / 8.2 nF dan ≈ 2.8 kHz.


## Medir la respuesta en frecuencia (lo pide la rúbrica)

Ver [VALIDACION.md](VALIDACION.md#4-respuesta-en-frecuencia-de-la-etapa-analógica-extra-a).
