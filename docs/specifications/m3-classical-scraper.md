# M3. Extracción clásica mediante selectores

**Desarrollador** A (Jairo Angulo). **Revisor** B (Pablo Pacheco).

## Propósito e interfaces

Procesar exclusivamente las fichas HTML locales de M2 de forma determinista con Beautiful Soup; no efectuar peticiones HTTP, ni usar LLM. Desde la raíz:

```sh
python -m src.classical_scraper --manifest data/raw/urls.csv --crawl-log data/raw/crawl_log.csv --raw-dir data/raw --output-dir data/processed
```

Las entradas son el manifiesto de M1, el registro de M2 y los archivos
`books/<doc_id>.html`. Se cruzan por `doc_id`; debe coincidir el SHA-256 de la
URL y la URL del log. Solo se procesan capturas `ok` HTTP 200 con ruta esperada,
bytes y SHA-256 coincidentes. No se consultan ni descargan enlaces de portadas.
Manifiesto o log con cabecera insuficiente, identificador inválido o duplicado,
o URL contradictoria producen error de entrada, sin publicar nuevos resultados.
Una ficha no adquirida o corrupta se registra y se omite. Una ficha válida con
campos ausentes o inválidos conserva su fila parcial.

## Salidas UTF-8

- `books_classical.csv`: una fila por documento válido, en orden de manifiesto.
  Columnas exactas: `doc_id,book_id,title,category,description,price,currency,rating,available_stock,number_of_reviews,image_url,source_url,scraped_at`.
  `doc_id` y `source_url` provienen del manifiesto; `scraped_at` es el instante UTC del procesamiento (ISO 8601 +00:00).
- `classical_errors.csv`: `doc_id,source_url,field,reason`; una incidencia por atributo ausente/inválido, documento no verificable (`__document__`) o UPC duplicado (una incidencia por cada documento implicado). Un valor desconocido es un campo vacío; cero es un valor explícito.
- `classical_summary.json`: población, capturas válidas procesadas, omitidas,
  filas parciales, incidencias por campo, duplicados de UPC, cobertura y
  latencias de extracción (media y mediana, ms). Los tiempos son mediciones
  de esta ejecución, no parte de la comparación semántica. Los archivos se
  sustituyen atómicamente de forma individual al finalizar.

| Campo | Tipo / selector |
|---|---|
| book_id | Cadena literal UPC en tabla por encabezado; no convertir a entero. |
| title | Texto de `.product_main h1` o h1 específico de `article.product_page`. |
| category | Penúltimo elemento de breadcrumb (categoría, no título); si falta, vacío. |
| description | Texto de los párrafos tras el encabezado Product Description hasta el siguiente bloque; conserva todo el contenido, normaliza espacios, no interpreta el texto. |
| price, currency | Precio **incl. tax** desde tabla por encabezado, decimal no negativo; GBP si símbolo £ o GBP (otras monedas no inferidas). |
| rating | Clase One, Two, Three, Four, Five de una valoración no ambigua en el bloque del título principal → entero 1–5. Nunca tomar estrellas de recomendaciones; si falta, vacío e incidencia. |
| available_stock | Número explícito de unidades en Availability; Out of stock explícito → 0, In stock sin cantidad → desconocido. |
| number_of_reviews | Entero no negativo de Number of reviews; cero se conserva. |
| image_url | URL absoluta HTTP(S) de la imagen de la ficha (no tarjetas ajenas), resuelta contra source_url. |

La tabla de campos se localiza semánticamente por los encabezados, no por
posición. La normalización usa espacios simples y conserva caracteres Unicode;
el parser elimina etiquetas sin retirar contenido sustantivo. Las etiquetas inline no introducen espacios artificiales dentro de una palabra ni antes de puntuación; los saltos y separaciones estructurales sí separan el texto. Ejemplo: UPC
`000123`, precio `£12.30` → `book_id="000123", price=12.30, currency=GBP`.
El valor literal cero de reseñas y de stock no se confunde con ausencia.

## Aceptación y pruebas

- Una fila por captura válida, IDs únicos y orden estable; duplicados UPC
  reportados conservando ambas filas.
- Preservar título completo, descripción Unicode, precio incl. tax y ceros;
  resolver URL relativa; no completar campos ausentes con suposiciones.
- Casos simulados: precio excl. vs incl., título largo y Unicode, múltiples
  párrafos, ausencia de descripción/stock/rating, stock explícito cero,
  etiquetas/clases modificadas, HTML hash incorrecto, log incompleto y
  duplicados. Prueba local pequeña desde manifiesto y registro a CSV.
- Ejecutar `python -m pytest -q` sin Internet. Verificar resultados sobre
  las 1.000 fichas compartidas de M2 sin volver a descargarlas.
- Código de salida 0 si se procesan todas las fichas válidas del manifiesto;
  1 si se omiten documentos o se produce error de entrada/salida. Las
  incidencias de campos no descartan una captura.
