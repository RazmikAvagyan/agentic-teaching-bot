"""Lesson-planning agent: runs every step from slides to a Markdown package + email draft."""

import re
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from agents import prompts
from llm_backend import LLMError, generate, generate_json
from tools.logger import TraceLogger, new_run
from tools.slides import SlideRetriever, chunk_slides, load_slides
from tools.web_search import search_and_verify

ROOT = Path(__file__).resolve().parent.parent
CITATION_RE = re.compile(r"\[\s*slides?\s+([^\]]*)\]", re.IGNORECASE)
# words of the email template; an LLM intro containing them would repeat it
REPEATS_TEMPLATE = re.compile(r"package|attach|lesson[- ]plan|e-?mail|փաթեթ|կցված|դասի պլան", re.I)
RECAP_WORDS = ("recap", "q&a", "ամփոփ")
RECAP_SECTION = {  # added if the LLM forgets the final recap section
    "english": ("Recap & Q&A", "Summarize the key points and answer students' questions."),
    "armenian": ("Ամփոփում և հարցեր", "Ամփոփել հիմնական կետերը և պատասխանել ուսանողների հարցերին։"),
    "bilingual": ("Ամփոփում / Recap & Q&A", "Ամփոփում և հարցեր / Summarize key points and answer questions."),
}


def compact_overview(slides, per_slide_chars=150, max_chars=6000):
    """One short line per slide, '[Slide N] title: start of text', for EVERY slide."""
    budget = max(40, max_chars // max(len(slides), 1)) - 1  # chars per line incl. newline
    lines = []
    for s in slides:
        body = " ".join(s["text"].split("\n", 1)[1].split()) if "\n" in s["text"] else ""
        line = f"[Slide {s['slide_no']}] {s['title']}: {body[:per_slide_chars]}".rstrip(": ")
        lines.append(line[:budget])
    return "\n".join(lines)


def normalize_citations(text, valid):
    """Turn [Slide 4, Slide 7] / [Slide 13, 15] / [Slide 42-53] into separate [Slide N]
    tags, dropping slide numbers that are not in `valid`."""
    def repl(m):
        nums = []
        for a, b, single in re.findall(r"(\d+)\s*[-–—]\s*(\d+)|(\d+)", m.group(1)):
            if single:
                nums.append(int(single))
            else:
                a, b = int(a), int(b)
                nums.extend(range(a, b + 1) if 0 <= b - a <= 30 else [a, b])
        keep = list(dict.fromkeys(n for n in nums if n in valid))
        return " ".join(f"[Slide {n}]" for n in keep)

    text = CITATION_RE.sub(repl, str(text))
    return re.sub(r" +([.,;:])", r"\1", re.sub(r"  +", " ", text)).strip()


def _cell(text):
    """Make text safe for a Markdown table cell."""
    return str(text).replace("|", "\\|").replace("\n", " ")


def _domain(url):
    """'https://www.Example.com/x' -> 'example.com'."""
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _too_similar(activity, example, threshold=0.6):
    """True if more than `threshold` of the example's words already appear in the activity."""
    def words(t):
        return set(re.findall(r"\w+", CITATION_RE.sub("", str(t)).lower()))
    a, e = words(activity), words(example)
    return bool(e) and len(a & e) / len(e) > threshold


@dataclass
class LessonRequest:
    """What the teacher asked for."""
    duration_min: int
    audience: str
    language: str  # "English", "Armenian" or "bilingual Armenian/English"
    email: str = ""


class LessonAgent:
    """Runs the lesson-planning steps; results are kept in self.state."""

    def __init__(self, slides_path, request, tracer, progress=None):
        self.slides_path = slides_path
        self.req = request
        self.tracer = tracer
        self.progress = progress
        self.run_dir = tracer.run_dir  # runs/run_NNN/
        self.state = {}
        self.valid = set()

    # --- helpers ---------------------------------------------------------
    def _say(self, text):
        if self.progress:
            self.progress(text)

    def _messages(self, template, **fields):
        """System + user message; templates without {overview} simply ignore it."""
        system = prompts.SYSTEM.format(language=self.req.language)
        user = template.format(overview=self.state.get("overview", ""),
                               language=self.req.language, **fields)
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def _clean_slides(self, numbers):
        """Keep only slide numbers that exist in the deck (no duplicates)."""
        out = []
        for n in numbers if isinstance(numbers, list) else []:
            try:
                n = int(n)
            except (TypeError, ValueError):
                continue
            if n in self.valid and n not in out:
                out.append(n)
        return out

    def _cite(self, text):
        return normalize_citations(text, self.valid)

    def _title(self):
        return self.state.get("plan", {}).get("title") or Path(self.slides_path).stem

    def _concept_names(self):
        return ", ".join(c["name"] for c in self.state["concepts"]["concepts"])

    # --- part 1: slides -> summary, concepts, plan ------------------------
    def load(self):
        self._say("Reading slides...")
        with self.tracer.step("load"):
            slides = load_slides(self.slides_path)
            self.retriever = SlideRetriever(chunk_slides(slides))
            self.valid = {s["slide_no"] for s in slides}
            self.state["slides"] = slides
            self.state["overview"] = compact_overview(slides)
        return slides

    def summarize(self):
        self._say("Writing summary...")
        with self.tracer.step("summary"):
            text = generate(self._messages(prompts.SUMMARY), max_tokens=500)
            self.state["summary"] = self._cite(text)
        return self.state["summary"]

    def concept_map(self):
        self._say("Building concept map...")
        with self.tracer.step("concepts"):
            data = generate_json(self._messages(prompts.CONCEPTS), max_tokens=900)
            concepts = []
            for c in (data.get("concepts") or [])[:8]:
                if isinstance(c, dict) and c.get("name"):
                    concepts.append({"name": str(c["name"]),
                                     "slides": self._clean_slides(c.get("slides")),
                                     "why_important": str(c.get("why_important", ""))})
            if not concepts:
                raise LLMError("Concept map came back empty.")
            self.state["concepts"] = {"concepts": concepts,
                                      "prerequisites": [str(p) for p in data.get("prerequisites") or []]}
        return self.state["concepts"]

    def _excerpts(self, max_chars=2500):
        """Top BM25 chunks for each concept, deduplicated, within max_chars."""
        parts, seen, used = [], set(), 0
        for c in self.state["concepts"]["concepts"]:
            for hit in self.retriever.search(c["name"], k=2):
                if hit["chunk_id"] in seen:
                    continue
                piece = f"[Slide {hit['slide_no']}] {hit['text']}"
                if used + len(piece) > max_chars:
                    return "\n".join(parts)
                seen.add(hit["chunk_id"])
                parts.append(piece)
                used += len(piece) + 1
        return "\n".join(parts)

    def plan(self):
        self._say("Planning the lesson...")
        with self.tracer.step("plan"):
            msgs = self._messages(prompts.PLAN, concepts=self._concept_names(),
                                  excerpts=self._excerpts(),
                                  duration_min=self.req.duration_min, audience=self.req.audience)
            plan = generate_json(msgs, max_tokens=1500)
            if not isinstance(plan.get("sections"), list) or not plan["sections"]:
                raise LLMError("Lesson plan has no sections.")
            plan["sections"] = [s for s in plan["sections"] if isinstance(s, dict)]
            for sec in plan["sections"]:
                sec["slides"] = self._clean_slides(sec.get("slides"))
            if not isinstance(plan.get("objectives"), list):
                plan["objectives"] = []
            self._ensure_recap(plan)
            self._fix_timing(plan)
            self.state["plan"] = plan
        return plan

    def _ensure_recap(self, plan):
        """Make sure the last section is a 'Recap & Q&A' (added if missing)."""
        last = plan["sections"][-1]
        if not any(w in str(last.get("title", "")).lower() for w in RECAP_WORDS):
            lang = self.req.language.lower()
            key = "bilingual" if "bilingual" in lang else "armenian" if "armenian" in lang else "english"
            title, activity = RECAP_SECTION[key]
            plan["sections"].append({"minutes": 4, "title": title, "activity": activity,
                                     "example": "", "slides": []})
        if len(plan["sections"]) < 2:
            raise LLMError("Lesson plan has no content sections besides the recap.")

    def _fix_timing(self, plan):
        """Recap (last section) gets 3-5 min; content sections + exercise are scaled so
        everything sums exactly to the requested duration."""
        target = self.req.duration_min
        plan["duration_min"] = target
        if not isinstance(plan.get("exercise"), dict):
            plan["exercise"] = {"title": "", "instructions": "", "minutes": 0}
        content, recap, ex = plan["sections"][:-1], plan["sections"][-1], plan["exercise"]

        def minutes(x):
            try:
                return max(0, int(round(float(x.get("minutes", 0)))))
            except (TypeError, ValueError):
                return 0

        before = [x.get("minutes") for x in plan["sections"] + [ex]]
        llm_total = sum(minutes(x) for x in plan["sections"]) + minutes(ex)
        recap["minutes"] = min(5, max(3, minutes(recap)))
        rest = target - recap["minutes"]
        # every content section gets at least 1 minute; the exercise may be 0 (missing)
        mins = [max(1, minutes(x)) for x in content] + [minutes(ex)]
        total = sum(mins)
        if total != rest:
            mins = [max(1, round(m * rest / total)) if m else 0 for m in mins]
            mins[-2] += rest - sum(mins)  # rounding difference -> last content section
            while mins[-2] < 1:           # rare: take overshoot from the longest item
                mins[mins.index(max(mins))] -= 1
                mins[-2] += 1
        for x, m in zip(content + [ex], mins):
            x["minutes"] = m
        if [x["minutes"] for x in plan["sections"] + [ex]] != before:
            self.state["timing_adjusted"] = (f"LLM total was {llm_total} min; adjusted to {target} min "
                                             f"(recap {recap['minutes']} min)")

    # --- part 2: web research ---------------------------------------------
    def research(self):
        self._say("Searching the web for resources...")
        with self.tracer.step("research"):
            errors = self.state.setdefault("research_errors", [])
            fields = dict(title=self._title(), concepts=self._concept_names())

            try:
                data = generate_json(self._messages(prompts.QUERIES, **fields), max_tokens=150)
                queries = [str(q) for q in data.get("queries") or [] if str(q).strip()][:3]
            except Exception as e:
                errors.append(f"Query generation failed: {e}"[:200])
                queries = []
            if not queries:  # fallback: title + first concept
                queries = [self._title(), self.state["concepts"]["concepts"][0]["name"]]
            if not any(re.search(r"paper|arxiv", q, re.I) for q in queries):
                main = self.state["concepts"]["concepts"][0]["name"]
                queries = queries[:2] + [f"{main} original paper arxiv"]
            self.state["queries"] = queries

            found, search_errors = search_and_verify(queries, per_query=5, max_total=8)
            errors.extend(search_errors)
            results, domains = [], set()  # at most 1 result per domain
            for r in found:
                if _domain(r["url"]) not in domains:
                    domains.add(_domain(r["url"]))
                    results.append(r)
            self.state["search_results"] = results
            if not results:
                errors.append("No verified web results found.")
                self.tracer.log("research", "error", error="; ".join(errors)[:500])
                self.state["resources"] = []
                return []

            listing = "\n".join(f"[{i}] {r['title']} - {r['snippet'][:150]}" for i, r in enumerate(results))
            picks = []
            try:
                data = generate_json(self._messages(prompts.PICKS, results=listing,
                                                    audience=self.req.audience, **fields),
                                     max_tokens=400)
                for p in data.get("picks") or []:
                    try:
                        i = int(p["index"])
                    except (TypeError, ValueError, KeyError):
                        continue
                    if 0 <= i < len(results) and i not in [x[0] for x in picks]:
                        picks.append((i, str(p.get("why", "")).strip()))
                picks = picks[:5]
            except Exception as e:
                errors.append(f"Result selection failed, using first results: {e}"[:200])
            # fallback / top-up to 3 with the first unpicked results (snippet as justification)
            for i in range(len(results)):
                if len(picks) >= 3:
                    break
                if i not in [x[0] for x in picks]:
                    picks.append((i, results[i]["snippet"][:200]))
            # URL and title always come from the search results, never from the LLM
            self.state["resources"] = [{"title": results[i]["title"], "url": results[i]["url"],
                                        "why": why or results[i]["snippet"][:200]} for i, why in picks]
        return self.state["resources"]

    # --- part 3: revision -------------------------------------------------
    def _run_checks(self):
        """Rule-based checks on the plan; list of {name, ok, detail}."""
        plan, target = self.state["plan"], self.req.duration_min
        ex = plan.get("exercise") or {}
        total = sum(s.get("minutes", 0) for s in plan["sections"]) + ex.get("minutes", 0)
        # the final Recap & Q&A section does not need its own slide
        no_slides = [i for i, s in enumerate(plan["sections"][:-1], 1) if not s.get("slides")]
        n_obj, n_res = len(plan.get("objectives", [])), len(self.state.get("resources", []))

        def check(name, ok, detail):
            return {"name": name, "ok": bool(ok), "detail": detail}

        return [
            check("Minutes sum to duration", total == target, f"{total}/{target} min"),
            check("At least 1 exercise", ex.get("instructions") and ex.get("minutes", 0) > 0,
                  ex.get("title") or "missing"),
            check("3-5 objectives", 3 <= n_obj <= 5, f"{n_obj} objectives"),
            check("Every section cites a slide", not no_slides,
                  "all sections" if not no_slides else f"sections without slides: {no_slides}"),
            check("At least 3 web resources", n_res >= 3, f"{n_res} resources"),
        ]

    def revise(self):
        self._say("Reviewing the plan...")
        with self.tracer.step("revise"):
            plan = self.state["plan"]
            checks = self._run_checks()
            self.state["checks"] = checks
            failed = "; ".join(f"{c['name']} ({c['detail']})" for c in checks if not c["ok"]) or "none"
            plan_text = "\n".join(
                f"[{i}] {s.get('minutes')} min | {s.get('title')} | {s.get('activity')} | "
                f"example: {s.get('example')} | slides {s.get('slides')}"
                for i, s in enumerate(plan["sections"], 1))

            notes, applied = [], []
            try:
                data = generate_json(self._messages(prompts.REVIEW, plan_text=plan_text,
                                                    failed_checks=failed, audience=self.req.audience,
                                                    duration_min=self.req.duration_min),
                                     max_tokens=500)
                notes = [str(x) for x in data.get("issues") or [] if str(x).strip()][:4]
                for f in (data.get("fixes") or [])[:3]:
                    try:
                        i, field, value = int(f["section"]) - 1, f["field"], str(f["new_value"]).strip()
                    except (TypeError, ValueError, KeyError):
                        continue
                    if 0 <= i < len(plan["sections"]) and field in ("activity", "example", "title") and value:
                        plan["sections"][i][field] = self._cite(value)[:400]
                        applied.append(f"section {i + 1}: {field}")
            except Exception as e:
                notes.append(f"LLM review skipped: {e}"[:200])

            self._fix_timing(plan)
            self.state["revision_notes"] = notes
            self.state["revision_fixes"] = applied
            self.state["checks"] = self._run_checks()  # final status after fixes
        return notes

    # --- part 4: output -----------------------------------------------------
    def timed_rows(self):
        """[(start_min, end_min, title, item)] in class order: content sections ->
        exercise -> Recap & Q&A (the last section)."""
        plan = self.state["plan"]
        ex = plan.get("exercise") or {}
        items = [(s.get("title", ""), s) for s in plan["sections"][:-1]]
        if ex.get("minutes"):
            items.append(("Exercise", {"minutes": ex["minutes"], "activity": ex.get("title", "")}))
        items.append((plan["sections"][-1].get("title", ""), plan["sections"][-1]))
        rows, t = [], 0
        for title, s in items:
            rows.append((t, t + s["minutes"], title, s))
            t += s["minutes"]
        return rows

    def render_markdown(self):
        """The full lesson package as Markdown."""
        st, plan, c = self.state, self.state["plan"], self._cite
        ex = plan.get("exercise") or {}
        out = [f"# {c(self._title())}", "",
               f"**Audience:** {self.req.audience}  ",
               f"**Duration:** {self.req.duration_min} min  ",
               f"**Language:** {self.req.language}", "",
               "## Summary", c(st.get("summary", "")), "",
               "## Learning objectives"]
        out += [f"{i}. {c(o)}" for i, o in enumerate(plan.get("objectives", []), 1)]

        out += ["", "## Concept map"]
        for con in st["concepts"]["concepts"]:
            tags = " ".join(f"[Slide {n}]" for n in con["slides"])
            out.append(f"- **{con['name']}** {tags} - {c(con['why_important'])}")
        out += ["", "**Prerequisites:**"] + [f"- {p}" for p in st["concepts"]["prerequisites"]]

        out += ["", "## Timed lesson plan", "",
                "| Time (min) | Section | Activity | Slides |", "|---|---|---|---|"]
        for start, end, title, s in self.timed_rows():
            activity = c(s.get("activity", ""))
            if s.get("example") and not _too_similar(s.get("activity", ""), s["example"]):
                activity += f" *Example:* {c(s['example'])}"
            slides = ", ".join(str(n) for n in s.get("slides", []))
            out.append(f"| {start}-{end} | {_cell(c(title))} | {_cell(activity)} | {slides} |")

        out += ["", "## Exercise", f"**{c(ex.get('title', ''))}** ({ex.get('minutes', 0)} min)", "",
                c(ex.get("instructions", "")), "",
                "## Recap", c(plan.get("recap", "")), "",
                "## Web resources"]
        res = st.get("resources", [])
        out += [f"- [Web {k}] {r['title']} - {r['url']} - {r['why']}" for k, r in enumerate(res, 1)]
        if not res:
            out.append("- No verified web resources found.")
        for e in st.get("research_errors", []):
            out.append(f"- *Note:* {e}")

        out += ["", "## Revision notes"]
        out += [f"- {c(n)}" for n in st.get("revision_notes", [])] or ["- No issues reported."]
        if st.get("revision_fixes"):
            out.append(f"- Applied fixes: {', '.join(st['revision_fixes'])}")
        if st.get("timing_adjusted"):
            out.append(f"- Timing: {st['timing_adjusted']}")
        out += ["", "**Checks:**"]
        out += [f"- {'✅' if k['ok'] else '❌'} {k['name']} ({k['detail']})" for k in st.get("checks", [])]

        out += ["", "## Grounding",
                "- [Slide N] = content taken from slide N of the uploaded lecture",
                "- [Web K] = content from web resource K (verified, working URL)", ""]
        return "\n".join(out)

    def email_draft(self):
        """(subject, body) in the chosen language: Python template + one LLM intro sentence."""
        self._say("Drafting the email...")
        with self.tracer.step("email_draft"):
            title, d, aud = self._title(), self.req.duration_min, self.req.audience
            try:
                intro = generate(self._messages(prompts.EMAIL_INTRO, title=title,
                                                concepts=self._concept_names()),
                                 temperature=0.3, max_tokens=80)
                intro = normalize_citations(intro, set()).strip('"')  # empty set = drop all [Slide N]
                cut = max(intro.rfind(ch) for ch in ".!։")  # drop a cut-off half sentence
                intro = intro[:cut + 1] if cut > 20 else intro
                if "[" in intro or re.match(r"(hi|hello|dear|բարև|հարգելի)\b", intro, re.I) \
                        or REPEATS_TEMPLATE.search(intro):
                    intro = ""  # placeholder, second greeting or repeats the template -> template only
            except Exception:
                intro = ""

            objectives = [normalize_citations(o, set()) for o in self.state["plan"].get("objectives", [])[:3]]
            obj = "\n".join(f"{i}. {o}" for i, o in enumerate(objectives, 1))
            n = len(self.state.get("resources", []))
            en = (f"Please find attached the lesson-planning package for the lecture \"{title}\".\n\n"
                  f"- Duration: {d} minutes\n- Audience: {aud}\n\nMain learning objectives:\n{obj}\n\n"
                  f"The package includes a summary, a concept map, a timed lesson plan with an exercise, "
                  f"{n} verified web resources and revision notes.\n"
                  f"The full package is attached as a Markdown file.")
            hy = (f"Կցված է «{title}» դասախոսության դասի պլանավորման փաթեթը։\n\n"
                  f"- Տևողություն՝ {d} րոպե\n- Լսարան՝ {aud}\n\nՈւսուցման հիմնական նպատակները՝\n{obj}\n\n"
                  f"Փաթեթը ներառում է ամփոփում, հասկացությունների քարտեզ, ժամանակացույցով դասի պլան՝ "
                  f"վարժությամբ, {n} ստուգված վեբ աղբյուր և վերանայման նշումներ։\n"
                  f"Ամբողջական փաթեթը կցված է Markdown ֆայլի տեսքով։")
            lang = self.req.language.lower()
            if "bilingual" in lang:
                greet, main, sign = "Հարգելի գործընկեր / Dear colleague,", f"{hy}\n\n---\n\n{en}", "Հարգանքով / Best regards,"
                subject = f"Դասի պլան / Lesson plan: {title} ({d} min)"
            elif "armenian" in lang:
                greet, main, sign = "Հարգելի գործընկեր,", hy, "Հարգանքով՝"
                subject = f"Դասի պլան՝ {title} ({d} րոպե)"
            else:
                greet, main, sign = "Dear colleague,", en, "Best regards,"
                subject = f"Lesson plan: {title} ({d} min)"
            body = "\n\n".join(p for p in [greet, intro, main, f"{sign}\nTeaching Assistant Bot"] if p)
            self.state["email"] = {"subject": subject, "body": body}
        return subject, body

    def run_all(self):
        """Run every step in order, save runs/run_NNN/package.md; returns its path."""
        self.load()
        self.summarize()
        self.concept_map()
        self.plan()
        self.research()
        self.revise()
        self._say("Writing the package...")
        with self.tracer.step("render"):
            md = self.render_markdown()
            path = self.run_dir / "package.md"
            path.write_text(md, encoding="utf-8")
            self.state["markdown"], self.state["package_path"] = md, str(path)
        self.email_draft()
        self._say("Done!")
        return path


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python -m agents.orchestrator <slides.pdf|slides.pptx>")

    req = LessonRequest(duration_min=60, audience="3rd-year CS students", language="English")
    run_dir = new_run({"slides_file": sys.argv[1], "chat_id": "cli", "duration_min": req.duration_min,
                       "audience": req.audience, "language": req.language})
    tracer = TraceLogger(run_dir)
    agent = LessonAgent(sys.argv[1], req, tracer, progress=lambda m: print(f"[{datetime.now():%H:%M:%S}] {m}"))
    try:
        path = agent.run_all()
        sample = ROOT / "examples" / "sample_output.md"
        sample.parent.mkdir(exist_ok=True)
        shutil.copy(path, sample)
        print(f"\nPackage saved to {path}\nCopy saved to {sample}\n")
        print("=== EMAIL PREVIEW ===")
        print("Subject:", agent.state["email"]["subject"], "\n")
        print(agent.state["email"]["body"])
    except Exception as e:
        print(f"Failed: {type(e).__name__}: {e}")
    print("\n=== STEP TIMES ===\n" + tracer.summary())
