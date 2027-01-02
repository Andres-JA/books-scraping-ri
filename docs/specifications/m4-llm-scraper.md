# M4. Extracción mediante LLM

**Desarrollador B** Pablo Pacheco. **Revisor A** Jairo Angulo.

**Issue** [#7](https://github.com/Andres-JA/books-scraping-ri/issues/7).

## Propósito y entradas

Extraer con un LLM los mismos diez atributos de M3 y generar, por separado, un enriquecimiento semántico de las mismas 50 fichas. Se usa la captura local de M2. Cada `doc_id` de `sample_50.csv` debe existir en `urls.csv` y tener una captura válida según `crawl_log.csv`. Antes de procesar una ficha se comprueban su ruta, tamaño y SHA-256.

El modelo recibe el HTML local. El CSV clásico y la anotación manual se reservan para la comparación posterior. El prompt trata el HTML como datos y le pide al modelo ignorar las instrucciones que aparezcan en la ficha. La propuesta inicial es probar un modelo local con Ollama y registrar el modelo y la versión elegidos antes de la corrida final.

## Muestra y referencia manual

- Ordenar por `doc_id` las 1.000 fichas válidas. Separarlas en dos grupos según tengan o no descripción. El CSV de M3 sirve para localizar candidatas sin descripción y el faltante se confirma en el HTML original.
- Con `random.Random(42)`, seleccionar primero una ficha sin descripción y luego 49 con descripción, sin reemplazo, sobre ambos grupos ordenados. La selección fija incluye 50 fichas únicas de 23 categorías y está en `data/gold_standard/sample_50.csv` con `doc_id,source_url` y en orden de `doc_id`.
- Pablo anota las primeras 25 filas de datos y Jairo las otras 25. Luego cada uno verifica las 25 del otro en las fichas originales. Resolver discrepancias en conjunto y guardar los diez campos, alineados por `doc_id`, en `gold_extraction.csv` junto con las notas de anotación.
- Usar las mismas reglas de comparación para M3 y M4. Conservar el UPC como texto, usar el precio con impuestos, normalizar espacios y URLs, preservar ceros explícitos y dejar vacíos los valores desconocidos. La descripción se anota como texto literal. Usar fichas externas a la muestra para ajustar el prompt y fijar la muestra y la referencia antes de medir los resultados finales.

## Extracción literal

La respuesta del modelo contiene un objeto `fields` y otro `evidence`. Ambos usan las diez claves del contrato de M3. `null` representa un dato que falta o carece de evidencia. El precio se devuelve como cadena decimal y se valida como decimal no negativo. La valoración es un entero de 1 a 5. Stock y reseñas son enteros no negativos. `image_url` se guarda como URL absoluta HTTP(S).

Por ejemplo, si el HTML contiene `<tr><th>Price (incl. tax)</th><td>£12.30</td></tr>`, los campos `price` y `currency` deben ser `"12.30"` y `"GBP"`. La evidencia de ambos puede ser esa fila literal. El mismo importe en una fila de precio sin impuestos no sustenta esos campos.

| Archivo | Contenido |
|---|---|
| `data/processed/books_llm.csv` | UTF-8, una fila por ficha, con las mismas 13 columnas y el mismo orden de `books_classical.csv`. El código añade `doc_id`, `source_url` y `scraped_at` UTC. |
| `data/processed/llm_evidence.jsonl` | Un registro por ficha con valor propuesto, evidencia literal y estado por campo, más los intentos y errores de ejecución. |

Validar JSON, claves, tipos y rangos. Comprobar que la evidencia existe en el HTML y que corresponde al campo y al valor. Por ejemplo, resolver el `src` literal de la portada contra la URL de la ficha y compararlo con la URL devuelta. Un valor sin evidencia válida se marca como ausente y se registra el motivo. Ante un timeout o una respuesta inválida se realiza un reintento. Si el fallo persiste, se conserva la fila con la procedencia y los atributos vacíos.

## Enriquecimiento semántico

Guardar en `data/processed/books_enriched.jsonl` un registro por ficha con `doc_id`, `main_topic`, `secondary_topics`, `keywords` y `target_audience`. Cada atributo puede ser nulo. El filtro conservador exige que la cita aparezca en el título o la descripción validados y que contenga la propuesta completa, incluido cada elemento de una lista. La coincidencia textual queda pendiente de revisión semántica. Las propuestas y citas originales se conservan en `fields`. M6 cruza por `doc_id` y toma solo los campos con decisión explícita `semantic_reviewed`.

Guardar en `data/processed/m4_run.json` los prompts, esquemas, versión de Ollama, nombre y digest del modelo, configuración, hardware y duración. Los JSONL guardan por ficha la latencia, los reintentos y los tokens que reporte Ollama. Registrar el costo de API si se usa un servicio remoto.

## Criterios de aceptación y pruebas

- Las tres salidas cubren los mismos 50 `doc_id`, sin duplicados y con trazabilidad al HTML.
- Un valor explícito aceptado tiene tipo, rango y evidencia válida. Los campos ausentes se distinguen de cero. Los fallos quedan registrados y conservan su fila.
- Las inferencias están separadas de la extracción literal y mantienen su evidencia.
- Las pruebas usan respuestas simuladas. Cubren una ficha válida, JSON inválido, tipo incorrecto, valor inventado, evidencia que pertenece a otro campo, campo ausente, timeout e instrucciones incrustadas en el HTML. Jairo aporta y ejecuta sus casos independientes en el PR.
