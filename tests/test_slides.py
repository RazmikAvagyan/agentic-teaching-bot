"""Slide parsing, chunking, retrieval and bad files."""

import pytest
from pptx import Presentation

from conftest import SLIDES, make_pdf
from tools.slides import SlideError, SlideRetriever, chunk_slides, deck_overview, load_slides


def test_pdf_parsing(deck):
    slides = load_slides(deck)
    assert len(slides) == len(SLIDES)
    assert slides[0] == {"slide_no": 1, "title": "Retrieval Augmented Generation",
                         "text": SLIDES[0]}
    assert slides[3]["title"] == "RETRO"


def test_empty_pages_are_skipped_but_keep_numbers(tmp_path):
    slides = load_slides(make_pdf(tmp_path / "gaps.pdf", ["First", "", "Third"]))
    assert [s["slide_no"] for s in slides] == [1, 3]


def test_pptx_parsing(tmp_path):
    pres = Presentation()
    slide = pres.slides.add_slide(pres.slide_layouts[1])
    slide.shapes.title.text = "Embeddings"
    slide.placeholders[1].text = "Word2vec and GloVe"
    pres.save(tmp_path / "deck.pptx")
    assert load_slides(tmp_path / "deck.pptx")[0]["title"] == "Embeddings"


def test_chunks_keep_slide_numbers():
    slides = [{"slide_no": 7, "title": "Long", "text": "word " * 250}]
    chunks = chunk_slides(slides, max_words=120)
    assert [len(c["text"].split()) for c in chunks] == [120, 120, 10]
    assert {c["slide_no"] for c in chunks} == {7}


def test_retriever_finds_right_slide(deck):
    retriever = SlideRetriever(chunk_slides(load_slides(deck)))
    assert retriever.search("cross-attention decoder", k=1)[0]["slide_no"] == 4


def test_overview_truncated(deck):
    assert len(deck_overview(load_slides(deck), max_chars=100)) <= 100


@pytest.mark.parametrize("name, content", [
    ("notes.docx", b"PK\x03\x04 not slides"),        # unsupported type
    ("corrupt.pdf", b"this is not a pdf"),           # cannot be opened
    ("corrupt.pptx", b"not a zip file"),
])
def test_bad_files_raise_slide_error(tmp_path, name, content):
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(SlideError):
        load_slides(path)


def test_empty_pdf_raises_slide_error(tmp_path):
    with pytest.raises(SlideError, match="No text found"):
        load_slides(make_pdf(tmp_path / "scanned.pdf", ["", ""]))


def test_missing_file_raises_slide_error(tmp_path):
    with pytest.raises(SlideError):
        load_slides(tmp_path / "missing.pdf")
