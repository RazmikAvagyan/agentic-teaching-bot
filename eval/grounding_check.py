"""Grounding check: do sentences that cite [Slide N] share content words with those slides?

Usage: python -m eval.grounding_check <package.md> <slides.pdf|pptx> [--no-verify]

overlap(sentence) = share of the sentence's content words that also appear in the text of
the slides it cites (lowercase, stopwords and common teaching verbs removed, light stemming).
[Web K] entries are counted and their URLs are checked again with an HTTP request.
"""

import re
import sys

from tools.slides import load_slides
from tools.web_search import verify_url

TAG_RE = re.compile(r"\[Slide (\d+)\]")
WEB_RE = re.compile(r"\[Web (\d+)\][^\n]*?(https?://\S+)")
SKIP_SECTIONS = {"Revision notes", "Grounding"}  # comments about the plan / legend, not content claims
STOPWORDS = set("""
a an the and or but if then than so as at by for from in into of on onto to with without within
is are was were be been being it its this that these those there their they them we you he she
can could may might will would should must do does did not no nor only also very more most less
how why what which who whom when where while each both all any some such other one two using use
used uses via about over under between through like e g eg i ie etc per vs make makes made
explain explains show shows introduce introduces discuss compare understand identify explore
describe students student learn key concept concepts slide slides example lecture section
""".split())


def stem(word):
    """Very light stemming so 'retrieves' / 'retrieval' / 'retrieved' match."""
    for suffix in ("ations", "ation", "ings", "ing", "ies", "ers", "ed", "es", "er", "al", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def content_words(text):
    words = re.findall(r"[a-z][a-z0-9-]+", text.lower())
    return {stem(w) for w in words if w not in STOPWORDS and len(w) > 2}


def claims(markdown):
    """Yield (section, sentence, cited slide numbers) for every sentence with [Slide N] tags."""
    section = ""
    for line in markdown.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section in SKIP_SECTIONS or "[Slide" not in line:
            continue
        if line.startswith("|"):  # table row: keep the section title and activity cells
            cells = [c.strip() for c in line.strip("|").split("|")]
            line = " ".join(cells[1:3]) if len(cells) >= 3 else line
        line = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line).replace("**", "").replace("*Example:*", "\n")
        for part in line.split("\n"):
            # sentence end = ., ! or ? followed by a capital letter; tags may come before the period
            for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", part):
                nums = [int(n) for n in TAG_RE.findall(sentence)]
                if nums:
                    yield section, TAG_RE.sub("", sentence).strip(" .-"), nums


def main(package_path, slides_path, verify=True):
    text = {s["slide_no"]: s["text"] for s in load_slides(slides_path)}
    md = open(package_path, encoding="utf-8").read()

    rows = []
    for section, sentence, nums in claims(md):
        words = content_words(sentence)
        slide_words = set().union(*(content_words(text.get(n, "")) for n in nums))
        overlap = len(words & slide_words) / len(words) if words else 0.0
        rows.append((overlap, section, nums, sentence))

    print(f"Grounding check: {package_path} vs {slides_path} ({len(text)} slides with text)\n")
    print("10 lowest-overlap cited sentences:")
    print(f"{'overlap':>7}  {'section':<22} {'slides':<14} sentence")
    for overlap, section, nums, sentence in sorted(rows)[:10]:
        cited = ",".join(map(str, nums))
        print(f"{overlap:>7.2f}  {section[:22]:<22} {cited[:14]:<14} {sentence[:80]}")

    n = len(rows)
    good = sum(r[0] >= 0.3 for r in rows)
    print("\nSummary")
    print(f"  cited sentences:            {n}")
    print(f"  overlap >= 0.3:             {good}/{n} = {100 * good / n:.1f}%" if n else "  no cited sentences")
    if n:
        print(f"  average overlap:            {sum(r[0] for r in rows) / n:.2f}")
        print(f"  median overlap:             {sorted(r[0] for r in rows)[n // 2]:.2f}")
        by_section = {}
        for overlap, section, _, _ in rows:
            by_section.setdefault(section, []).append(overlap)
        for section, values in by_section.items():
            print(f"    {section:<26} n={len(values):<3} avg={sum(values) / len(values):.2f}")
    missing = sorted({x for r in rows for x in r[2] if x not in text})
    print(f"  citations of missing slides: {missing or 'none'}")

    webs = WEB_RE.findall(md)
    print(f"  [Web K] claims:             {len(webs)}")
    if verify:
        ok = [verify_url(url.rstrip(").,")) for _, url in webs]
        print(f"  URLs re-verified now:       {sum(ok)}/{len(webs)} return HTTP < 400")
        for (k, url), good_url in zip(webs, ok):
            print(f"    [Web {k}] {'OK  ' if good_url else 'FAIL'} {url}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("Usage: python -m eval.grounding_check <package.md> <slides.pdf|pptx> [--no-verify]")
    main(args[0], args[1], verify="--no-verify" not in sys.argv)
