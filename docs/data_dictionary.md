# Diccionario de datos

## `data/raw/urls.csv`

M1 genera un CSV UTF-8 con una fila por URL de ficha normalizada, ordenado por descubrimiento. M2 lee sus columnas por nombre.

| Columna | Tipo | Regla |
|---|---|---|
| `doc_id` | Cadena | SHA-256 hexadecimal de `source_url`, con 64 caracteres. Identifica el documento a través de todos los módulos. |
| `source_url` | URL | Dirección absoluta de la ficha en `https://books.toscrape.com/`. Conserva la consulta si existe y omite el fragmento. |
| `catalogue_url` | URL | Primera página del catálogo en que se encontró la ficha. |
| `discovered_at` | Fecha y hora | ISO 8601 con desfase `+00:00`. Registra el momento de descubrimiento en UTC. |

Todas las columnas son obligatorias. Los archivos HTML de catálogo conservan los bytes de la respuesta y se nombran con el SHA-256 hexadecimal de `catalogue_url` más `.html`. M2 conserva `doc_id` y `source_url` en su registro de adquisición.

## `data/raw/crawl_log.csv`

M2 genera un CSV UTF-8 con una fila por documento del manifiesto procesado. Cada HTML válido se guarda con sus bytes originales en `data/raw/books/<doc_id>.html`.

| Columna | Tipo | Regla |
|---|---|---|
| `doc_id` | Cadena | SHA-256 hexadecimal proveniente de `urls.csv`. |
| `source_url` | URL | URL de la ficha tomada de `urls.csv`. |
| `final_url` | URL | URL final recibida tras la solicitud HTTP; vacío si no hubo respuesta. |
| `status` | Cadena | `ok` cuando la ficha es válida y se guardó; `error` en caso contrario. |
| `http_status` | Entero (texto) | Código HTTP devuelto; vacío si no hubo respuesta. |
| `fetched_at` | Fecha y hora | Marca UTC en formato ISO 8601 (`+00:00`) del intento. |
| `elapsed_ms` | Entero | Tiempo empleado en milisegundos (≥ 0). |
| `bytes` | Entero | Longitud en bytes del HTML almacenado; vacío si falló. |
| `html_path` | Ruta | Ruta relativa POSIX respecto a `--output-dir` (`books/<doc_id>.html`); vacío si falló. |
| `sha256` | Cadena | Hash SHA-256 hexadecimal de los bytes escritos; vacío si falló. |
| `error` | Cadena | Diagnóstico del fallo; vacío cuando `status` es `ok`. |

M3 y M4 leen las fichas válidas desde `data/raw/books/<doc_id>.html` cruzando por `doc_id` con `urls.csv` y `crawl_log.csv`.

## `data/processed/books_classical.csv` (contrato común M3/M4)

CSV UTF-8, una fila por ficha válida; vacío representa desconocido, no cero.

| Columna | Tipo / regla |
|---|---|
| doc_id | SHA-256 del manifiesto, único |
| book_id | UPC literal de la ficha, cadena |
| title | Título completo |
| category | Categoría específica |
| description | Texto literal normalizado, nullable |
| price | Decimal no negativo, impuestos incluidos |
| currency | Código ISO observado (GBP para £) |
| rating | Entero entre 1 y 5 o nulo |
| available_stock | Entero no negativo o nulo |
| number_of_reviews | Entero no negativo o nulo |
| image_url | URL absoluta HTTP(S) de portada; sin descarga |
| source_url | URL del manifiesto |
| scraped_at | ISO 8601 UTC del procesamiento |

Errores por campo en `classical_errors.csv`: `doc_id,source_url,field,reason`;
`__document__` indica captura inválida/ausente; UPC repetido se informa sin
borrar registros. `classical_summary.json` contiene recuentos, cobertura,
incidencias, UPC duplicados y latencias de extracción.
