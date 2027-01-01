# M2. Descarga y almacenamiento de fichas HTML

**Desarrollador** B (Pablo Pacheco). **Revisor** A (Jairo Angulo).

## Propósito y entrada

El módulo `src/downloader.py` lee el manifiesto generado por M1 (`data/raw/urls.csv`) por nombre de columna (`doc_id`, `source_url`) y descarga cada ficha individual de `https://books.toscrape.com/` como paso independiente de la extracción.

Cada `doc_id` debe coincidir con el SHA-256 de `source_url` en UTF-8. Si una fila no coincide, se rechaza el manifiesto antes de hacer solicitudes o crear archivos.

Comando por defecto:

```sh
python -m src.downloader --manifest data/raw/urls.csv --output-dir data/raw
```

Parámetros configurables:

- `--manifest`: ruta al CSV de URLs de M1 (por defecto `data/raw/urls.csv`).
- `--output-dir`: carpeta base de salida (por defecto `data/raw`).
- `--delay`: pausa mínima en segundos entre solicitudes secuenciales (por defecto `1.0`; debe ser finita y ≥ `1.0`).
- `--timeout`: timeout HTTP en segundos (por defecto `15.0`; debe ser finito y > `0`).
- `--max-retries`: reintentos máximos por URL ante errores transitorios (por defecto `3`; entero ≥ `0`).
- `--max-retry-after`: espera máxima permitida cuando el servidor envía `Retry-After` en segundos (por defecto `60.0`; si se supera, se detiene la ejecución para no saturar al servidor).
- `--force`: vuelve a descargar fichas aunque ya figuren como válidas en el registro y en disco.

## Salidas e interfaz

- `data/raw/books/<doc_id>.html`: bytes originales de cada ficha válida recibida por HTTP 200, guardados mediante escritura atómica. Las páginas de error o respuestas no HTML no se escriben como libros válidos.
- `data/raw/crawl_log.csv`: registro UTF-8 con una fila por `doc_id` procesado, actualizado de forma incremental y atómica tras cada documento para permitir reanudación segura.

Columnas de `crawl_log.csv`:

| Columna | Tipo y significado |
|---|---|
| `doc_id` | Cadena SHA-256 hexadecimal proveniente de `urls.csv`. |
| `source_url` | URL original solicitada desde `urls.csv`. |
| `final_url` | URL final reportada por la respuesta HTTP (vacío si no hubo respuesta). |
| `status` | Estado final: `ok` o `error`. |
| `http_status` | Código HTTP como cadena (vacío si no hubo respuesta). |
| `fetched_at` | Fecha y hora del intento en UTC, formato ISO 8601 (`+00:00`). |
| `elapsed_ms` | Duración del intento en milisegundos (entero ≥ 0). |
| `bytes` | Tamaño del archivo HTML guardado en bytes (vacío si no se guardó). |
| `html_path` | Ruta relativa POSIX del HTML guardado (`books/<doc_id>.html`, vacío si falló). |
| `sha256` | Hash SHA-256 hexadecimal de los bytes guardados (vacío si falló). |
| `error` | Descripción breve del error (vacío si `status` es `ok`). |

Ejemplo de fila válida:

```text
8496bf8dba16...,https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html,https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html,ok,200,2026-12-30T18:00:00+00:00,142,51234,books/8496bf8dba16....html,9f1a...,
```

M3 y M4 consumen los archivos HTML locales desde `data/raw/books/` y los vinculan por `doc_id` usando `crawl_log.csv` y `urls.csv`.

## Precondiciones, restricciones y errores

- Solicitudes estrictamente secuenciales con al menos `1.0` segundo de pausa entre peticiones al mismo host.
- Validar que cada `source_url` pertenezca al origen `https://books.toscrape.com/` antes de solicitarla; no se permiten otros hosts ni esquemas.
- No seguir redirecciones fuera del origen permitido ni almacenar respuestas cuyo `Content-Type` no sea `text/html` o `application/xhtml+xml`.
- Reintentar solo errores transitorios (`Timeout`, `ConnectionError`, HTTP `5xx` y `429`) con espera creciente exponencial (`delay * 2^intento`) o el valor de `Retry-After` (segundos o fecha HTTP) cuando sea mayor.
- No reintentar errores permanentes de cliente (por ejemplo HTTP `404` o `403`) ni contenido no HTML.
- Ante HTTP 429 persistente o un `Retry-After` superior al límite en una respuesta 429 o 5xx, se registra el fallo y se detiene la corrida (`stopped_rate_limit = True`), incluso si no quedan reintentos. Si una respuesta 5xx aún indica una espera positiva y ya no se puede reintentar, también se detiene la corrida. La espera solicitada por el servidor se aplica a cualquier petición posterior al mismo host.
- Reanudación: sin `--force`, se omite cualquier `doc_id` que ya esté en `crawl_log.csv` con `status == "ok"`, cuyo archivo exista en `books/<doc_id>.html` y cuyo SHA-256 coincida con el registrado. Si el archivo falta o su hash no coincide, se descarga nuevamente.
- Si falla la escritura en disco, eliminar el archivo temporal, no marcar el documento como `ok` y conservar el error en `crawl_log.csv`.
- Al finalizar, reportar total en manifiesto, válidas adquiridas (descargadas + reutilizadas), errores, detención por limitación (si ocurrió) y cobertura (`válidas / URLs únicas`). Tras una detención, la cobertura sigue contando las fichas válidas ya guardadas. Devolver código `0` si la cobertura es completa y `1` si hubo errores o se detuvo la corrida.

## Criterios de aceptación

- Una ejecución sobre `urls.csv` guarda cada HTML válido con sus bytes originales en `data/raw/books/<doc_id>.html`.
- `crawl_log.csv` contiene las 11 columnas exactas en UTF-8 y conserva tanto éxitos como fallos.
- Volver a ejecutar el comando sobre una captura completa o parcial no descarga nuevamente fichas válidas existentes.
- El reporte calcula correctamente la cobertura = fichas válidas adquiridas / URLs únicas del manifiesto.
- Todas las pruebas automatizadas usan mocks y archivos temporales sin consultar internet.

## Pruebas previstas

- Descarga válida: bytes exactos, `sha256`, `bytes`, `http_status`, `final_url`, `fetched_at` en UTC y `elapsed_ms`.
- Timeout con reintentos limitados y registro de fallo sin crear HTML.
- HTTP `404`: sin reintentos y sin guardar página de error.
- HTTP `429` simulado con `Retry-After`: respeta espera y se recupera si el siguiente intento devuelve `200`, o detiene la corrida si persiste.
- `Retry-After` mayor al límite permitido: detiene la ejecución y registra el error.
- Contenido no HTML (`application/json`): rechazado sin guardar archivo.
- Reanudación: omite fichas válidas ya registradas y re-descarga una cuyo archivo local fue alterado o borrado.
- Fallo de escritura en disco: registra el error sin dejar archivo corrupto ni `status == "ok"`.
- Validación de parámetros (`--delay < 1`, `--timeout <= 0`, `--max-retries < 0`) y códigos de salida de `main()`.
