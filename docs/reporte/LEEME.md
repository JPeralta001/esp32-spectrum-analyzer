# Reporte en Overleaf (formato IEEE, 2 columnas)

## Subirlo
1. En Overleaf: **New Project → Upload Project** → elige `reporte_overleaf.zip`.
2. **Menu → Compiler: pdfLaTeX**, luego **Recompile**.
3. Lo que aparece en **rojo entre corchetes** es lo que falta completar. En el editor busca `\pend` (Ctrl+F) para recorrerlos.

## Figuras
Las figuras van en la carpeta `figuras/` del proyecto de Overleaf. Si una imagen falta, el documento **compila igual** y muestra un recuadro con su nombre.

| Archivo esperado | De dónde sale |
|---|---|
| `espectro_nota_real.pdf`, `notas_octava5_real.pdf` | Ya incluidas (datos reales de tu micrófono) |
| `v1_1000Hz.pdf`, `v3_cuadrada.pdf`, `v4_9kHz.pdf`… | Captura de la GUI (📷) → `py generar_figuras.py <csv> <nombre> [fmax] [frecuencias a marcar]` |
| `esquematico.png` | Foto o dibujo del circuito (por ejemplo, de CircuitLab o KiCad) |
| `respuesta_frecuencia.pdf` | Tu medición de la respuesta del Extra A |

Ejemplo para V1, desde esta carpeta:
```
py generar_figuras.py ..\..\pc\capturas\captura_20261125_101500_espectro.csv v1_1000Hz 2000 1000
```
Las figuras se generan en PDF vectorial, del ancho de una columna, con ejes y unidades.

## Consejos para el formato a 2 columnas
* Figuras de una columna: `\begin{figure}` … `\figura{nombre}{\columnwidth}{…}`.
* Figuras que ocupan las 2 columnas (como el diagrama de bloques): `\begin{figure*}` y `\textwidth`.
* Las tablas anchas también pueden ir en `table*`.
* Límite: 12 páginas sin contar anexos. Los anexos van después de `\appendices`.
