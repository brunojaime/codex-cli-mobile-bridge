# Medir quién decide mejor que terminaste de hablar

Compara el corte actual (Silero, 0,55 s) con otro detector sobre notas de voz reales. Resultado del 24/12/2026 en
`docs/llamada-fin-de-habla.md`. Sin audios ni textos en el repo: son privados.

En una carpeta de trabajo fuera de Syncthing, con las notas en `audios/<origen>/` (están en `.data/feedback_audio` de Batata y
Lenovo) y el modelo en `modelo/`, correr los seis en orden **desde esa carpeta**. `2_transcribir.py` usa `mlx_whisper` (el
entorno del Bridge); 3 y 4, un entorno propio con `numpy onnxruntime transformers sherpa_onnx`. Unos 3 minutos en total.

Las etiquetas de `4_medir.py` (C = frase completa, D = dudosa, el resto cortada al medio) son posiciones de `puntos.json` para
esas 74 notas y ese modelo de voz: con otros audios hay que volver a etiquetar, leyendo el texto **antes** de correr el modelo.
