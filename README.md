# Books Scraping RI

Proyecto de Recuperación de Información sobre el catálogo de demostración [Books to Scrape](https://books.toscrape.com/).

## M1. Descubrimiento de fichas

Requiere Python 3.13. Desde la raíz del repositorio:

```sh
python -m venv .venv
```

Activa el entorno con `.venv\Scripts\Activate.ps1` en PowerShell o `source .venv/bin/activate` en Bash. Después ejecuta:

```sh
python -m pip install -r requirements.txt
python -m pytest -q
python -m src.crawler --output-dir data/raw
```

El crawler guarda los HTML originales del catálogo en `data/raw/catalogue/` y genera `data/raw/urls.csv`. Este manifiesto es la entrada de M2, el descargador de fichas. Coordinen las ejecuciones del equipo y reutilicen las capturas. El intervalo entre solicitudes se puede aumentar con `--delay`.

El repositorio incluye el [manifiesto de M1](data/raw/urls.csv) con las 1.000 URLs del recorrido inicial. M2 puede leerlo inmediatamente después de clonar el repositorio. Para repetir el recorrido y conservar esa copia, usa `python -m src.crawler --output-dir data/raw/reproduccion`.

- [Especificación de M1](docs/specifications/m1-crawler.md)
- [Especificación de M2](docs/specifications/m2-downloader.md)
- [Arquitectura e inspección del catálogo](docs/architecture.md)
- [Diccionario de datos](docs/data_dictionary.md)
- [Registro de revisión](docs/review_log.md)

## M2. Adquisición de fichas HTML

Con el entorno virtual activo y desde la raíz del repositorio:

```sh
python -m src.downloader --manifest data/raw/urls.csv --output-dir data/raw
```

Guarda los bytes originales de cada ficha válida en `data/raw/books/<doc_id>.html` y actualiza `data/raw/crawl_log.csv` de forma incremental para poder reanudar sin volver a descargar archivos válidos (use `--force` para forzar una descarga nueva). Coordina la corrida completa con el equipo para no duplicar solicitudes al sitio.

## Flujo de trabajo

Cada módulo parte de una especificación y un Issue. El desarrollador publica una rama corta desde `main` y abre un PR hacia `main` con evidencias. El compañero ejecuta las pruebas y añade casos independientes. El PR se integra después de la aprobación del revisor y con las pruebas satisfactorias.


## M3. Extractor clásico

Con la captura compartida de M2 en `data/raw/books/` y el manifiesto y registro incluidos en el repositorio, ejecutar:

```sh
python -m src.classical_scraper --manifest data/raw/urls.csv --crawl-log data/raw/crawl_log.csv --raw-dir data/raw --output-dir data/processed
python -m pytest -q
```

Genera `data/processed/books_classical.csv`, `classical_errors.csv` y `classical_summary.json` sin peticiones a Internet. En la captura original: 1.000 registros, 2 descripciones ausentes conservadas como nulos, sin UPC duplicados ni documentos omitidos. M4 respeta el mismo contrato. Los HTML originales se comparten entre integrantes y no se suben a Git.

- [Especificación de M3](docs/specifications/m3-classical-scraper.md)

## M4. Extracción con LLM

Con los HTML originales en `data/raw/books/` y Ollama en ejecución, comprueba el
nombre del modelo local con `ollama list`. Desde la raíz del repositorio:

```sh
python -m src.llm_scraper --model qwen2.5-coder:3b --hardware "CPU y GPU de la ejecución"
python -m pytest -q
```

El comando procesa la lista fija `data/gold_standard/sample_50.csv` y genera
`books_llm.csv`, `llm_evidence.jsonl`, `books_enriched.jsonl` y el registro
`m4_run.json` en `data/processed/`. Usa `--sample` y `--output-dir` para las
pruebas con fichas de desarrollo y una carpeta separada.

El extractor conserva las filas de las fichas con fallos y registra los intentos
y los valores rechazados. El enriquecimiento usa el título y la descripción
verificados en M4. Una coincidencia textual queda pendiente de revisión
semántica. M6 consume los valores con decisión explícita en
`data/processed/m4_semantic_review.jsonl`. Para reaplicar la validación y
esas decisiones a las propuestas guardadas de la corrida oficial, ejecutar
`python -m src.m4_revalidate`. Las pruebas automatizadas simulan el modelo.

La [referencia de extracción](data/gold_standard/gold_extraction.csv) y las
[notas de anotación](data/gold_standard/notes_extraction.md) se usan para evaluar
M3 y M4 en M5.

- [Especificación de M4](docs/specifications/m4-llm-scraper.md)

## M5. Evaluación de calidad y robustez

Reutiliza el gold standard congelado de M4 y los HTML originales de M2.
La comparación evalúa exactamente 50 × 10 campos por método y selecciona
10 fichas reproducibles con variantes locales sin cambiar los hechos. No
necesita anotaciones nuevas ni vuelve a descargar el sitio.

```sh
python -m src.m5_experiment --phase prepare
python -m src.m5_experiment --phase llm
python -m pytest -q
```

La primera fase produce la evaluación de calidad completa y robustez clásica.
La segunda requiere Ollama con el mismo digest/modelo/versión que M4 y
ejecuta las 20 extracciones literales reales (10 originales, 10 variantes).
Usa `--output` para una corrida separada. Las variantes tienen registros de
integridad independientes; no alteran M2. El reporte y la evidencia se
encuentran en [data/m5/report.md](data/m5/report.md).

- [Especificación M5](docs/specifications/m5-validation.md)
