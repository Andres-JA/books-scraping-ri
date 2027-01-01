# Arquitectura

M1 recorre las páginas del catálogo general y entrega el [manifiesto de URLs](data_dictionary.md) a M2. M2 se encarga de guardar las fichas, que funcionarán como entrada local para los extractores. La separación permite repetir las etapas de extracción reutilizando la misma captura.

## Inspección del catálogo

La portada anuncia 1.000 resultados. Los enlaces de las tarjetas se encuentran en `article.product_pod h3 a[href]` dentro de la respuesta HTML original. En la portada se observó `catalogue/a-light-in-the-attic_1000/index.html` como enlace a la primera ficha. El mismo tipo de enlace en `/catalogue/page-2.html` se resuelve relativo a `/catalogue/`. La paginación usa `li.next a[href]`, cuya primera referencia apunta a `catalogue/page-2.html`. Los enlaces necesarios para M1 están en el HTML recibido por HTTP y se pueden procesar sin ejecutar JavaScript.

Los selectores dependen del marcado de las tarjetas y de los controles de paginación. Si cambia la clase `product_pod` y se dejan de reconocer enlaces a fichas, la ejecución falla con un diagnóstico. Si deja de coincidir `li.next` antes de la última página, el recuento esperado de 1.000 fichas permite detectar que se recorrió solo parte del catálogo.

Se inspeccionó el HTML original de *A Light in the Attic* (Poetry), *Tipping the Velvet* (Historical Fiction), *Soumission* (Fiction), *Sharp Objects* (Mystery) y *Sapiens: A Brief History of Humankind* (History). En las cinco fichas, el título completo aparece en `.product_main h1`, la categoría en el penúltimo elemento de `.breadcrumb` y la tabla `table.table-striped` contiene las filas UPC, Price (incl. tax), Availability y Number of reviews. Estos datos de la ficha complementan el enlace y los datos abreviados que aparecen en las tarjetas del catálogo.

## Política de solicitudes

La comprobación inicial de `/robots.txt` devolvió HTTP 404. Para el catálogo se usan solicitudes secuenciales separadas al menos un segundo, con timeout. El crawler no sigue redirecciones. Si recibe una respuesta HTTP inesperada, registra el diagnóstico y detiene el recorrido. Las pruebas de CI usan HTML simulado y no consultan el sitio.

## M3: extracción local

M3 cruza manifiesto y registro, comprueba bytes y hash de cada ficha, y
procesa con Beautiful Soup (parser HTML). El título se obtiene de
`.product_main h1` con alternativa del h1 de la ficha; categoría del
breadcrumb, descripción tras Product Description, valoración de
`.star-rating`, portada de `#product_gallery img`. UPC, precio incl. tax,
stock y reseñas se extraen de la tabla por etiqueta (no por posición).
El resultado UTF-8 mantiene `doc_id`, URL fuente y hora UTC. Las incidencias
se publican por campo sin eliminar fichas válidas parciales. La clasificación
de un documento como válido depende de M2, no de la completitud de M3.
No hay descargas de red ni de imágenes en la extracción.
