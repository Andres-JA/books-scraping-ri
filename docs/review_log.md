# Registro de revisión y uso de IA

## M1. Descubrimiento de fichas

- Desarrollador A (Jairo Angulo) y revisor B. Implementación en `feature/crawler`. [Issue #1](https://github.com/Andres-JA/books-scraping-ri/issues/1)
- Uso de IA. Se pidió a Codex revisar la guía, preparar el primer push de A y excluir el notebook de referencia. Se usó la IA para redactar la especificación inicial, implementar el crawler y preparar las pruebas del desarrollador. La revisión previa a la entrega debe comprobar el contrato con M2 y los casos de prueba.
- Decisión de implementación. Se usan los enlaces observados en el HTML para descubrir las fichas y la paginación. La guía se excluye por nombre para poder incorporar después `notebooks/experiments.ipynb`.
- Evidencia del desarrollador. `python -m pytest -q` ejecutó ocho pruebas locales con respuestas simuladas, incluidas paginación relativa, control de alcance, duplicados, ciclos y fallos HTTP.
- Cobertura observada con `python -m src.crawler --output-dir data/raw`. Se guardaron 50 páginas del catálogo y se obtuvieron 1.000 URLs únicas, sin duplicados ni errores. Al repetir el recorrido con los HTML guardados se obtuvieron las mismas URLs, identificadores y páginas de procedencia.
- Revisión de B, pruebas independientes e integración pendientes.
