# M1. Descubrimiento de URLs

**Desarrollador** A (Jairo Angulo). **Revisor** B.

## Entrada y alcance

El comando `python -m src.crawler` empieza en `https://books.toscrape.com/` y sigue los enlaces de paginación del catálogo general. Usa solicitudes secuenciales, con un segundo de pausa como mínimo y timeout configurable. La duración de la pausa se puede aumentar si lo requiere el sitio o el equipo.

Los enlaces deben pertenecer al origen HTTPS de Books to Scrape. Las páginas del catálogo se identifican por la portada y por rutas `/catalogue/page-N.html`. Las fichas se descubren en tarjetas de producto. Sus enlaces se registran sin solicitarlos. Las categorías, las imágenes y las redirecciones quedan fuera del recorrido.

## Salidas e interfaz con M2

Por defecto se escriben `data/raw/catalogue/*.html` con los bytes recibidos y `data/raw/urls.csv` en UTF-8. `--output-dir` permite elegir otra carpeta. El nombre de cada captura es el SHA-256 hexadecimal de su URL de catálogo normalizada seguido de `.html`.

| Columna | Tipo y significado |
|---|---|
| `doc_id` | Cadena SHA-256 hexadecimal de la `source_url` normalizada, estable entre ejecuciones. |
| `source_url` | URL HTTPS absoluta de la ficha, sin fragmento y con la consulta original. |
| `catalogue_url` | URL absoluta de la primera página de catálogo donde se descubrió la ficha. |
| `discovered_at` | Fecha y hora de descubrimiento en UTC, formato ISO 8601. |

Ejemplo de `source_url`: `https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html`. M2 usa `source_url` para solicitar la ficha y `doc_id` para asociar el archivo local y el registro de adquisición. El diccionario de datos mantiene el orden de las columnas.

## Comportamiento y criterios de aceptación

- Resolver enlaces relativos contra la página actual, conservar la consulta y descartar fragmentos. Registrar cada ficha una sola vez.
- Mantener una cola de páginas pendientes y un conjunto de URLs visitadas. Finalizar cuando se agote la cola, incluso si una página enlaza a una ya visitada.
- Conservar el HTML original del catálogo y reportar páginas guardadas, URLs únicas, duplicados y errores. La referencia del sitio es de 50 páginas y 1.000 fichas; si difiere, registrar la cobertura observada e investigar la diferencia.
- Ante un error de red, una respuesta distinta de HTTP 200, contenido que no sea HTML, una página sin enlaces válidos a fichas o un error de escritura, terminar con código distinto de cero y un diagnóstico. Las capturas ya escritas quedan disponibles para diagnóstico. El manifiesto se reemplaza solo después de un recorrido exitoso.

## Pruebas previstas

Con HTML y respuestas simuladas, comprobar la paginación relativa, la página final sin siguiente enlace, duplicados por fragmento, conservación de la consulta, ciclos, enlaces externos y fuera de alcance, y errores HTTP. Comparar el manifiesto y verificar que solo se soliciten páginas del catálogo. La comprobación manual contra la web registra la cobertura real por separado.
