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
