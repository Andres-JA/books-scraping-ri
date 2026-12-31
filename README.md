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
