# M5 — Evaluación de calidad y robustez

Desarrollador A; revisor B. Basado en la sección 11 de la consigna. M3 y M4 se
congelan en el commit de integración `6cdf191bbad2e397ae7851bb9ae5b884b7d0fc16`.
No se modifican los selectores, los prompts, el gold ni la muestra para mejorar
la puntuación. Se reutiliza la referencia anotada de M4; no se crea otro Excel.

## Contrato de evaluación

- 50 fichas, diez campos literales, 500 comparaciones por método; alinear por
  `doc_id`, incluida una fila ausente como diez nulos y fallo de ejecución.
- Referencia y reglas de `data/gold_standard/notes_extraction.md`: espacios y
  Unicode NFC, conservar contenido, mayúsculas, puntuación y UPC textual; moneda
  ISO y precio decimal incluido impuesto; enteros, nulos y ceros distintos;
  resolver portada a URL absoluta. Un valor inválido no cuenta como nulo.
- Correcto (incluye nulo/nulo), omisión (gold presente, salida nula), error
  (gold y salida presentes, distintos) e invención (gold nulo, salida presente).
  Exactitud: correctos / todos; exactitud presente: correctos presentes /
  presentes gold; completitud: no nulos sobre presentes gold / presentes gold.
  Valores sin respaldo: tasa sobre todas las salidas no nulas, no entre nulos.
  Con evidencia desconocida se informa cobertura, no se presume soporte.
- Verificar datos directamente contra el HTML original; no usar M3 como gold.
  Para M4, además exigir evidencia verificada vinculada al mismo valor. Una
  propuesta rechazada se conserva como incidencia; su salida publicada es nula.
  Enriquecimiento semántico no forma parte de estos diez campos.

## Robustez emparejada

Selección reproducible: ordenar los 50 doc_id, elegir 10 con
`random.Random(2027).sample(...,10)` y volver a ordenar. Para cada ficha, según
posición módulo 3: (0) cambiar clasificaciones de breadcrumb, detalles y
galería e id de portada, (1) invertir filas de tabla y cambiar clase, (2)
envolver título con span, insertar comentario no visible y cambiar id de
descripción. Preservar las clases de valoración (incluido el número de
estrellas) y todos los hechos. No tocar el sitio remoto ni originales.
Una lectura estructural independiente comprueba los diez hechos contra gold en
ambas versiones. Registrar hashes, transformación y ruta por ficha.
El registro de variantes no representa descargas reales.
Ejecutar M3 y M4 congelados en las 10 originales y 10 variantes, sin
reentrenar/ajustar. M4 usa misma versión Ollama, digest, opciones y timeout de
M4; sólo etapa literal, porque la métrica compara atributos literales. Delta
= exactitud modificada menos exactitud original en esas mismas 100 celdas.

## Tiempo, costo y reproducibilidad

Cronometrar lectura/validación de bytes, preparación, extracción y validación
de salida, incluidos reintentos. Excluir descarga común y enriquecimiento.
Para la muestra 50, usar la corrida M4 real archivada (tiempo literal previo
a revalidación posterior, declarada como no cronometrada); medir M3 sobre
la misma muestra sin tocar resultados integrados. No imputar tiempo a etapas
no medidas ni pretender que hardware distinto constituye benchmark controlado.
API local: costo API no aplica (no es costo energético cero). Registrar
fallos de ejecución y cobertura; una llamada fallida no elimina una ficha.

Con los originales compartidos en `data/raw/books/`:

```sh
python -m src.m5_experiment --phase prepare
python -m src.m5_experiment --phase llm
python -m pytest -q
```

El segundo comando requiere Ollama con `qwen2.5-coder:3b` (digest y versión de
`data/processed/m4_run.json`); comprueba identidad antes de invocar el modelo.
No se simula robustez LLM. Las pruebas unitarias usan datos sintéticos.
La ejecución completa produce `data/m5/`: tabla global/por campo,
latencia media y mediana, registros de ejecución, variantes, comparación
de robustez, gráfico y casos de errores con evidencia. `--output` permite
reproducir la corrida en una carpeta aparte sin sobrescribir el registro.

## Corrida de robustez LLM pendiente

El piloto CPU remoto confirmó digest y versión exactos, pero su prefill
(2.048/4.935 tokens en 62,24 s) no era viable bajo el timeout congelado.
Se interrumpió antes de producir una salida. No se midió un supuesto delta
LLM y no se sustituyó la inferencia por simulación ni replay.
El revisor puede usar la misma instalación GPU de M4 para obtener las
veinte salidas reales, ejecutar las pruebas y aportar su revisión.
