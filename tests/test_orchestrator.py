"""Agent logic with the fake LLM: timing, citations, research, end-to-end package."""

import json
import random

import pytest

import llm_backend
import tools.web_search as web
from agents.orchestrator import normalize_citations
from conftest import FAKE_RESULTS

VALID = set(range(1, 67))


# --- citations ---------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("A [Slide 4, Slide 7].", "A [Slide 4] [Slide 7]."),
    ("B [Slide 13, 15, 16]", "B [Slide 13] [Slide 15] [Slide 16]"),
    ("C [Slide 42-45]", "C [Slide 42] [Slide 43] [Slide 44] [Slide 45]"),
    ("D [Slide 42–44]", "D [Slide 42] [Slide 43] [Slide 44]"),
    ("E [Slides 4 and 99]", "E [Slide 4]"),
    ("F [Slide 99].", "F."),
    ("G [slide 2; 3]", "G [Slide 2] [Slide 3]"),
])
def test_normalize_citations(text, expected):
    assert normalize_citations(text, VALID) == expected


# --- timing --------------------------------------------------------------------
def _total(plan):
    return sum(s["minutes"] for s in plan["sections"]) + plan["exercise"]["minutes"]


def test_timing_random_plans(make_agent):
    """Whatever minutes the LLM returns, the plan sums exactly to the duration."""
    rng = random.Random(0)
    agent = make_agent()
    for _ in range(300):
        duration = rng.randint(10, 240)
        agent.req.duration_min = duration
        n = rng.randint(1, 8)
        plan = {"sections": [{"title": f"S{i}", "minutes": rng.choice([0, 1, 5, 17, 40, "x", None, 7.6])}
                             for i in range(n)],
                "exercise": {"minutes": rng.randint(0, 30)} if rng.random() < 0.8 else None}
        if rng.random() < 0.5:
            plan["sections"].append({"title": "Recap & Q&A", "minutes": rng.randint(0, 15)})
        agent._ensure_recap(plan)
        agent._fix_timing(plan)
        assert _total(plan) == duration
        assert 3 <= plan["sections"][-1]["minutes"] <= 5
        assert all(s["minutes"] >= 1 for s in plan["sections"])


def test_recap_added_when_missing(make_agent):
    agent = make_agent(language="Armenian")
    plan = {"sections": [{"title": "A", "minutes": 30}, {"title": "B", "minutes": 30}],
            "exercise": {"minutes": 10}}
    agent._ensure_recap(plan)
    agent._fix_timing(plan)
    assert plan["sections"][-1]["title"] == "Ամփոփում և հարցեր"
    assert _total(plan) == 60


# --- research --------------------------------------------------------------
def _agent_with_concepts(make_agent):
    agent = make_agent()
    agent.load()
    agent.concept_map()
    return agent


def test_research_uses_only_search_urls(make_agent, fake_llm, fake_search):
    agent = _agent_with_concepts(make_agent)
    resources = agent.research()
    allowed = {r["url"] for r in FAKE_RESULTS}
    assert resources and all(r["url"] in allowed for r in resources)
    assert "https://evil.example/fake" not in json.dumps(agent.state["resources"])


def test_research_one_result_per_domain(make_agent, fake_llm, fake_search):
    agent = _agent_with_concepts(make_agent)
    domains = [r["url"].split("/")[2].removeprefix("www.") for r in agent.research()]
    assert len(domains) == len(set(domains))


def test_research_adds_paper_query(make_agent, fake_llm, fake_search):
    agent = _agent_with_concepts(make_agent)
    agent.research()
    assert any("original paper" in q for q in fake_search[0])


def test_failed_web_search_pipeline_continues(make_agent, fake_llm):
    """The real search_and_verify runs, but DDGS raises (no network): no crash, error recorded."""
    agent = make_agent()
    path = agent.run_all()
    assert agent.state["resources"] == []
    assert any("Search failed" in e for e in agent.state["research_errors"])
    assert "No verified web resources found." in path.read_text()
    trace = [json.loads(line) for line in agent.tracer.path.read_text().splitlines()]
    assert any(r["step"] == "research" and r["status"] == "error" for r in trace)
    assert {r["step"] for r in trace if r["status"] == "ok"} >= {"plan", "revise", "render", "email_draft"}


def test_search_and_verify_drops_unverified(monkeypatch):
    class FakeDDGS:
        def text(self, query, max_results, backend):
            return [{"title": "ok", "href": "https://good.example/a", "body": "x"},
                    {"title": "dead", "href": "https://dead.example/b", "body": "y"},
                    {"title": "pin", "href": "https://www.pinterest.com/c", "body": "z"}]
    monkeypatch.setattr(web, "DDGS", FakeDDGS)
    monkeypatch.setattr(web, "verify_url", lambda url: "good" in url)
    results, errors = web.search_and_verify(["q1", "q2"])
    assert [r["url"] for r in results] == ["https://good.example/a"] and errors == []


# --- LLM JSON helper ----------------------------------------------------------
def test_generate_json_retries_once(monkeypatch):
    answers = iter(["Sure! not json", '```json\n{"ok": true}\n```'])
    monkeypatch.setattr(llm_backend, "generate", lambda *a, **k: next(answers))
    assert llm_backend.generate_json([{"role": "user", "content": "x"}]) == {"ok": True}


def test_generate_json_raises_after_retry(monkeypatch):
    monkeypatch.setattr(llm_backend, "generate", lambda *a, **k: "never json")
    with pytest.raises(llm_backend.LLMError):
        llm_backend.generate_json([{"role": "user", "content": "x"}])


# --- end to end ------------------------------------------------------------------
REQUIRED_SECTIONS = ["## Summary", "## Learning objectives", "## Concept map", "**Prerequisites:**",
                     "## Timed lesson plan", "## Exercise", "## Recap", "## Web resources",
                     "## Revision notes", "**Checks:**", "## Grounding"]


def test_full_pipeline(make_agent, fake_llm, fake_search):
    agent = make_agent()
    path = agent.run_all()
    md = path.read_text()
    st = agent.state

    assert path.name == "package.md" and path.parent == agent.run_dir
    for section in REQUIRED_SECTIONS:
        assert section in md, section
    assert "[Slide 99]" not in md and "[Slide 42]" not in md       # non-existent slides dropped
    assert st["concepts"]["concepts"][0]["slides"] == [1]
    assert _total(st["plan"]) == 60
    assert "| 56-60 | Recap & Q&A |" in md                         # recap is the last timed row
    assert all(c["ok"] for c in st["checks"]), st["checks"]
    assert "[Web 1]" in md and "https://arxiv.org/abs/2005.11401" in md
    assert "*Example:* Compare BM25" not in md                      # example repeating the activity dropped

    subject, body = st["email"]["subject"], st["email"]["body"]
    assert subject.startswith("Lesson plan:")
    assert "This lecture focuses on" in body and body.count("lesson-planning package") == 1


def test_email_intro_dropped_if_it_repeats_template(make_agent, fake_llm, fake_search, monkeypatch):
    import agents.orchestrator as orch
    agent = make_agent()
    agent.load(); agent.concept_map(); agent.plan()
    monkeypatch.setattr(orch, "generate", lambda *a, **k: "Here's your lesson-planning package for RAG!")
    _, body = agent.email_draft()
    assert "Here's your" not in body and body.startswith("Dear colleague,\n\nPlease find attached")
