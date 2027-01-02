# Anotación de las 50 fichas

La [muestra fija](sample_50.csv) se seleccionó con semilla 42 según el método de la
[especificación de M4](../../docs/specifications/m4-llm-scraper.md). Pablo trabajó
las fichas 1 a 25 y Jairo las 26 a 50. Las hojas se prepararon con apoyo de IA.
Ambos verificaron las 25 fichas del otro contra los HTML originales y confirmaron
que no encontraron discrepancias. Un contraste técnico adicional comprobó los
500 campos contra las capturas verificadas de M2.

## Criterios de comparación

- Conservar el UPC como texto y normalizar los espacios del título, la categoría
  y la descripción. Preservar el contenido literal, las mayúsculas y la puntuación.
- Comparar el importe con impuestos como decimal y la moneda como código ISO en
  mayúsculas. Comparar stock, reseñas y valoración como enteros, conservando el cero.
- Registrar la URL absoluta de portada resuelta contra la URL de la ficha.
- Los campos vacíos representan datos ausentes. La ficha 6 carece de descripción
  en la captura original y su celda queda vacía.

El [CSV consolidado](gold_extraction.csv) conserva los 50 identificadores en el
orden de la muestra. Su SHA-256 al cerrar la anotación es `e68c056425bf0d32012b4bfd935c4af711384eb13b6a48bb1ebf7f66e2925d74`.
