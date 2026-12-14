"""Load lecture slides (PDF/PPTX), chunk them and search them with BM25."""

import re
import sys
from pathlib import Path

import pymupdf
from pptx import Presentation
from rank_bm25 import BM25Okapi


class SlideError(Exception):
    """Raised when a slide deck cannot be used."""


def _clean(text):
    """Strip each line and drop empty ones."""
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def _pdf_pages(path):
    """Return the raw text of each PDF page."""
    with pymupdf.open(path) as doc:
        return [page.get_text() for page in doc]


def _pptx_slides(path):
    """Return the raw text of each PPTX slide (all text boxes joined)."""
    pres = Presentation(path)
    pages = []
    for slide in pres.slides:
        parts = [s.text_frame.text for s in slide.shapes if s.has_text_frame]
        pages.append("\n".join(parts))
    return pages


def load_slides(path):
    """Read a PDF or PPTX file into a list of {slide_no, title, text} dicts."""
    path = Path(path)
    ext = path.suffix.lower()
    readers = {".pdf": _pdf_pages, ".pptx": _pptx_slides}
    if ext not in readers:
        raise SlideError(f"Unsupported file type '{ext}'. Please upload a PDF or PPTX file.")
    if not path.is_file():
        raise SlideError(f"File not found: {path}")

    try:
        pages = readers[ext](str(path))
    except Exception as e:
        raise SlideError(f"Could not open '{path.name}' (corrupt or invalid file): {e}") from None

    slides = []
    for no, raw in enumerate(pages, start=1):
        text = _clean(raw)
        if text:
            slides.append({"slide_no": no, "title": text.splitlines()[0], "text": text})

    if not slides:
        raise SlideError(
            f"No text found in '{path.name}'. It may contain only images (e.g. scanned slides)."
        )
    return slides


def chunk_slides(slides, max_words=120):
    """Split slides into chunks of at most max_words words, keeping slide_no."""
    chunks = []
    for s in slides:
        words = s["text"].split()
        for i in range(0, len(words), max_words):
            chunks.append({
                "chunk_id": len(chunks),
                "slide_no": s["slide_no"],
                "text": " ".join(words[i:i + max_words]),
            })
    return chunks


def _tokenize(text):
    """Lowercase word tokens."""
    return re.findall(r"\w+", text.lower())


class SlideRetriever:
    """BM25 search over slide chunks."""

    def __init__(self, chunks):
        if not chunks:
            raise SlideError("Cannot build a retriever from zero chunks.")
        self.chunks = chunks
        self.tokens = [set(_tokenize(c["text"])) for c in chunks]
        self.bm25 = BM25Okapi([_tokenize(c["text"]) for c in chunks])

    def search(self, query, k=5):
        """Return up to k chunks sharing a word with the query (with 'score'), best first."""
        q = _tokenize(query)
        scores = self.bm25.get_scores(q)
        hits = [i for i in range(len(self.chunks)) if self.tokens[i] & set(q)]
        hits.sort(key=lambda i: scores[i], reverse=True)
        return [{**self.chunks[i], "score": round(float(scores[i]), 3)} for i in hits[:k]]


def deck_overview(slides, max_chars=12000):
    """Join slides as '[Slide N] Title: text' lines, truncated to max_chars."""
    out, used = [], 0
    for s in slides:
        body = " ".join(s["text"].split()[len(s["title"].split()):])
        line = f"[Slide {s['slide_no']}] {s['title']}: {body}".rstrip(": ")
        if used + len(line) + 1 > max_chars:
            remaining = max_chars - used - 4
            if remaining > 20:
                out.append(line[:remaining] + "...")
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit('Usage: python -m tools.slides <file.pdf|file.pptx> "<query>"')

    try:
        slides = load_slides(sys.argv[1])
    except SlideError as e:
        sys.exit(f"Error: {e}")

    print(f"Slides with text: {len(slides)}\n")
    for s in slides[:3]:
        print(f"--- Slide {s['slide_no']}: {s['title']}")
        print(s["text"][:300], "\n")

    retriever = SlideRetriever(chunk_slides(slides))
    print(f'Top results for "{sys.argv[2]}":')
    for r in retriever.search(sys.argv[2], k=3):
        print(f"  [Slide {r['slide_no']}] score={r['score']}: {r['text'][:120]}...")
