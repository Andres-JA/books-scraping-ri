from hashlib import sha256

from src.classical_scraper import parse_book

URL = "https://books.toscrape.com/catalogue/ficha_1/index.html"
DOC_ID = sha256(URL.encode("utf-8")).hexdigest()
SCRAPED_AT = "2027-01-01T00:00:00+00:00"


def test_conserva_texto_con_etiquetas_dentro_de_palabras():
    html = """
    <article class="product_page">
      <div class="product_main"><h1>Ma<em>ñana</em></h1></div>
      <div id="product_description"><h2>Product Description</h2></div>
      <p>Una historia de caf<em>é</em>, invierno y té.</p>
    </article>
    """
    row, _ = parse_book(html.encode("utf-8"), DOC_ID, URL, SCRAPED_AT)

    assert (row["title"], row["description"]) == (
        "Mañana",
        "Una historia de café, invierno y té.",
    )


def test_registra_valoracion_ausente_aunque_haya_una_recomendacion():
    html = """
    <article class="product_page">
      <div class="product_main"><h1>Mi libro</h1></div>
      <aside><p class="star-rating Five">Otro libro</p></aside>
    </article>
    """
    row, errors = parse_book(html.encode("utf-8"), DOC_ID, URL, SCRAPED_AT)

    assert (row["rating"], any(error["field"] == "rating" for error in errors)) == (
        None,
        True,
    )
