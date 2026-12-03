import pytest


def make_pdf(pages: list[list[tuple[str, float]]]) -> bytes:
    """A tiny PDF: each page is a list of (text, font size) lines."""
    fitz = pytest.importorskip("pymupdf")
    d = fitz.open()
    for lines in pages:
        p = d.new_page()
        y = 80
        for text, size in lines:
            p.insert_text((60, y), text, fontsize=size)
            y += size * 2
    return d.tobytes()


@pytest.fixture
def pdf_bytes():
    return make_pdf
