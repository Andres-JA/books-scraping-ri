# M5 — resultados de evaluación

Referencia: 50 fichas × 10 campos; 500 comparaciones por método.

| Método | Exactitud | Exactitud presente | Completitud presente | Omisiones | Erróneos | Inventados | Errores ejecución |
|---|---:|---:|---:|---:|---:|---:|---:|
| classical | 100.00% | 100.00% | 100.00% | 0 | 0 | 0 | 0 |
| llm | 84.80% | 84.77% | 84.77% | 76 | 0 | 0 | 0 |

## Exactitud por campo

| Campo | Clásico | LLM |
|---|---:|---:|
| book_id | 100.00% | 94.00% |
| title | 100.00% | 100.00% |
| category | 100.00% | 62.00% |
| description | 100.00% | 48.00% |
| price | 100.00% | 98.00% |
| currency | 100.00% | 98.00% |
| rating | 100.00% | 94.00% |
| available_stock | 100.00% | 58.00% |
| number_of_reviews | 100.00% | 98.00% |
| image_url | 100.00% | 98.00% |

## Latencia

M3: leer/verificar HTML, parsear y validar tipos; M4: leer/verificar HTML, inferencia literal, validación y reintentos; no descargas ni enriquecimiento. La revalidación posterior de M4 no se cronometró. Hardware distinto; no interpretar como benchmark controlado.

| Método | Media (s/doc) | Mediana (s/doc) | Coste API |
|---|---:|---:|---|
| classical | 0.01285 | 0.00861 | No aplica (local) |
| llm | 14.80799 | 13.87550 | No aplica (local) |

## Evidencia

M4 rechazó 76 propuestas literales, que se mantienen nulas. La tasa de salidas no nulas sin respaldo se informa separadamente de las invenciones en quality_metrics.csv.

## Robustez

| Método | Original | Modificado | Delta (puntos porcentuales) |
|---|---:|---:|---:|
| classical | 100.00% | 92.00% | -8.00 |
| llm | Pendiente de corrida real | Pendiente | — |

Latencia emparejada y errores por documento están en results.json; los CSV muestran valores y evidencia. La variante no es una captura descargada: su registro copia metadatos de origen y cambia únicamente bytes/hash para verificación local.

## Errores concretos (evidencia íntegra en error_examples.csv)

- llm / `020cedda5d51` / available_stock: omission. Gold: 15; propuesta: 15; motivo: valor o evidencia sin respaldo para este campo.
- llm / `292f5353853f` / book_id: omission. Gold: 1dfe412b8ac00530; propuesta: 991; motivo: valor o evidencia sin respaldo para este campo.
- llm / `0632d1e07710` / category: omission. Gold: Default; propuesta: Books; motivo: valor o evidencia sin respaldo para este campo.
- llm / `fbd19af64bee` / currency: omission. Gold: GBP; propuesta: GBP; motivo: valor o evidencia sin respaldo para este campo.
- llm / `06cfe5a8ad09` / description: omission. Gold: In the highly anticipated Thinking, Fast and Slow, Kahneman takes us on a groundbreaking tour of the mind and explains the two systems that drive the way we think. System 1 is fast…; propuesta: In the highly anticipated Thinking, Fast and Slow, Kahneman takes us on a groundbreaking tour of the mind and explains the two systems that drive the way we think. System 1 is fast; motivo: valor o evidencia sin respaldo para este campo.
- llm / `93675ea4535b` / rating: omission. Gold: 1; propuesta: 3; motivo: valor o evidencia sin respaldo para este campo.
- llm / `07248e69e771` / available_stock: omission. Gold: 3; propuesta: 3; motivo: valor o evidencia sin respaldo para este campo.
- llm / `07af396b6879` / available_stock: omission. Gold: 12; propuesta: 12; motivo: valor o evidencia sin respaldo para este campo.
- llm / `13e77d38e768` / available_stock: omission. Gold: 1; propuesta: 1; motivo: valor o evidencia sin respaldo para este campo.
- llm / `19d075fc7d19` / available_stock: omission. Gold: 1; propuesta: 1; motivo: valor o evidencia sin respaldo para este campo.

## Interpretación

La exactitud incluye coincidencias nulo/nulo; la exactitud sobre presentes evita que estas inflen el resultado. Una omisión puede ser consecuencia de un rechazo conservador por evidencia, no necesariamente de una invención. No se modificaron M3/M4 para mejorar resultados en la muestra congelada.
Las diez variantes tienen exactamente los mismos hechos que sus originales, comprobados por una lectura estructural independiente. Los resultados de robustez sólo se presentan como reales cuando hay ejecución registrada.
En las fichas originales, M4 conserva 423 de 499 atributos presentes. La mayor parte de las omisiones se concentra en descripciones, stock y categoría: las descripciones recortadas y las pruebas de tabla sin etiqueta completa no superan la política conservadora de evidencia. Los ejemplos de UPC, categoría y rating también muestran propuestas incongruentes rechazadas. La tasa de invenciones publicadas es distinta de las propuestas incorrectas descartadas.
En M3, las pérdidas ante el renombrado de clases se concentran en categoría y portada: el contenido original sigue presente, pero los selectores no lo reconocen. No se corrige el extractor en el experimento.
El resultado de 50 fichas no mide el enriquecimiento inferido ni la recuperación de información; esos análisis son etapas posteriores.
