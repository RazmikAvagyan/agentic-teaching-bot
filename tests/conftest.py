"""Shared fixtures: no network, a fake LLM, generated slide decks, fake search results."""

import copy
import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agents.orchestrator as orch  # noqa: E402
import llm_backend  # noqa: E402
import tools.web_search as web  # noqa: E402
from agents.orchestrator import LessonAgent, LessonRequest  # noqa: E402
from tools.logger import TraceLogger  # noqa: E402

SLIDES = [
    "Retrieval Augmented Generation\nCombining retrieval with language models",
    "Sparse retrieval\nTF-IDF and BM25 match keywords between query and documents",
    "Dense retrieval\nDual encoders embed queries and documents with BERT",
    "RETRO\nRetrieved chunks are used with cross-attention in the decoder",
    "Long context\nRetrieved contexts can exceed the context window",
]

FAKE_RESULTS = [
    {"title": "RAG paper", "url": "https://arxiv.org/abs/2005.11401", "snippet": "Original RAG paper."},
    {"title": "RAG tutorial", "url": "https://www.example.com/rag", "snippet": "Step by step RAG."},
    {"title": "Same site", "url": "https://example.com/other", "snippet": "Duplicate domain."},
    {"title": "BM25 explained", "url": "https://docs.example.org/bm25", "snippet": "BM25 ranking."},
    {"title": "Dense retrieval", "url": "https://blog.example.net/dpr", "snippet": "Dual encoders."},
]

FAKE_PLAN = {
    "title": "Retrieval Augmented Generation",
    "audience": "3rd-year CS students",
    "duration_min": 60,
    "objectives": ["Explain RAG [Slide 1]", "Compare sparse and dense retrieval [Slide 2, 3]",
                   "Describe RETRO [Slide 4]"],
    "sections": [
        {"minutes": 15, "title": "What is RAG", "activity": "Introduce RAG [Slide 1].",
         "slides": [1, 99], "example": "A chatbot that looks up course notes."},
        {"minutes": 20, "title": "Retrievers", "activity": "Compare BM25 and dual encoders [Slide 2-3].",
         "slides": [2, 3], "example": "Compare BM25 and dual encoders."},
        {"minutes": 15, "title": "RETRO and long context", "activity": "Walk through RETRO [Slide 4].",
         "slides": [4, 5], "example": "Chunks attend to retrieved text."},
        {"minutes": 4, "title": "Recap & Q&A", "activity": "Summarize and answer questions.",
         "slides": [], "example": ""},
    ],
    "exercise": {"title": "Design a RAG system", "instructions": "Pick a retriever and justify it.",
                 "minutes": 10},
    "recap": "RAG adds retrieved knowledge to generation [Slide 1].",
}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any accidental call to the real LLM server or the web fails immediately."""
    def blocked(*args, **kwargs):
        raise RuntimeError("network is disabled in tests")
    monkeypatch.setattr(llm_backend.httpx, "post", blocked)
    monkeypatch.setattr(web.httpx, "get", blocked)
    monkeypatch.setattr(web, "DDGS", blocked)


def fake_generate(messages, temperature=0.3, max_tokens=1024):
    """Plain-text answers of the fake LLM."""
    prompt = messages[-1]["content"]
    if "focuses on" in prompt:
        return "This lecture focuses on how retrieval makes language models more factual."
    return "RAG combines retrieval and generation [Slide 1]. BM25 and dense retrievers differ [Slide 2, 3]."


def fake_generate_json(messages, max_tokens=1200):
    """JSON answers of the fake LLM, chosen by the prompt."""
    prompt = messages[-1]["content"]
    if "key concepts of this lecture" in prompt:
        return {"concepts": [{"name": "Retrieval Augmented Generation", "slides": [1, 42], "why_important": "core"},
                             {"name": "BM25", "slides": [2], "why_important": "baseline"}],
                "prerequisites": ["Language models"]}
    if "lesson plan for" in prompt:
        return copy.deepcopy(FAKE_PLAN)
    if "search queries" in prompt:
        return {"queries": ["rag tutorial", "bm25 retrieval", "dense retrieval"]}
    if "Web search results" in prompt:
        # tries to sneak in a URL: the agent must ignore it
        return {"picks": [{"index": 0, "why": "The original paper.", "url": "https://evil.example/fake"},
                          {"index": 1, "why": "Good tutorial."}, {"index": 42, "why": "Out of range."}]}
    if "review this plan" in prompt:
        return {"issues": ["Section 2 is dense."],
                "fixes": [{"section": 3, "field": "example", "new_value": "Search 'car' vs 'automobile' [Slide 2]."}]}
    raise AssertionError(f"unexpected prompt: {prompt[:80]}")


@pytest.fixture
def fake_llm(monkeypatch):
    monkeypatch.setattr(orch, "generate", fake_generate)
    monkeypatch.setattr(orch, "generate_json", fake_generate_json)


@pytest.fixture
def fake_search(monkeypatch):
    """search_and_verify returns FAKE_RESULTS; the call arguments are recorded."""
    calls = []

    def search(queries, per_query=5, max_total=8):
        calls.append(list(queries))
        return copy.deepcopy(FAKE_RESULTS), []
    monkeypatch.setattr(orch, "search_and_verify", search)
    return calls


def make_pdf(path, pages):
    """Write a PDF with one text page per string ('' = empty page)."""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
    doc.save(str(path))
    return path


@pytest.fixture
def deck(tmp_path):
    return make_pdf(tmp_path / "lecture.pdf", SLIDES)


@pytest.fixture
def make_agent(tmp_path, deck):
    def factory(duration=60, language="English"):
        tracer = TraceLogger(tmp_path / "runs" / "run_001")
        return LessonAgent(str(deck), LessonRequest(duration, "3rd-year CS students", language,
                                                    "teacher@example.com"), tracer)
    return factory
