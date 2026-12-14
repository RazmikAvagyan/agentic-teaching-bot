"""All LLM prompts in one place. Fill with str.format(); literal JSON braces are doubled."""

# Every user prompt starts with the same slide overview, so llama.cpp can reuse
# its prompt cache for that prefix across steps.

SYSTEM = (
    "You are a teaching assistant helping a lecturer prepare a class. "
    "Use only the slide content given. Cite slides as [Slide N]. "
    "Answer in {language}."
)

SUMMARY = """Lecture slides:
{overview}

Task: write a summary of this lecture for the teacher in 5-8 sentences.
Answer in {language}. Use only the slide content above. Cite slides as [Slide N]."""

CONCEPTS = """Lecture slides:
{overview}

Task: list the key concepts of this lecture (at most 8) and the prerequisites students need.
Answer in {language} (JSON keys stay in English). Use only the slide content above.
"slides" lists the slide numbers N where the concept appears.
Reply with only JSON in exactly this format:
{{"concepts": [{{"name": "...", "slides": [1, 2], "why_important": "..."}}],
 "prerequisites": ["..."]}}"""

PLAN = """Lecture slides:
{overview}

Key concepts: {concepts}

Relevant slide excerpts:
{excerpts}

Task: write a {duration_min}-minute lesson plan for {audience}.
Answer in {language} (JSON keys stay in English). Use only the slide content above.
Cite slides as [Slide N] in text and list slide numbers in "slides".
Give 3-5 objectives. Keep each "activity" and "example" to ONE short sentence.
The LAST item in "sections" must be a 3-5 minute "Recap & Q&A"; the exercise happens just before it.
Section minutes plus exercise minutes must sum to exactly {duration_min}.
Reply with only JSON in exactly this format:
{{"title": "...", "audience": "{audience}", "duration_min": {duration_min},
 "objectives": ["..."],
 "sections": [{{"minutes": 10, "title": "...", "activity": "...", "slides": [1], "example": "..."}},
              {{"minutes": 4, "title": "Recap & Q&A", "activity": "...", "slides": [], "example": ""}}],
 "exercise": {{"title": "...", "instructions": "...", "minutes": 10}},
 "recap": "..."}}"""

# The prompts below do not need the slide overview, so they stay short (fast on CPU).
# The SYSTEM prompt above (language, slides only, [Slide N]) is still sent with them.

QUERIES = """Lecture: {title}
Key concepts: {concepts}

Task: propose 3 short web search queries (at most 6 words each, always in English)
to find tutorials or explanations that help teach this lecture.
The 3rd query must find the original paper or an authoritative source for the main concept,
e.g. "<main concept> original paper arxiv".
Reply with only JSON in exactly this format:
{{"queries": ["...", "...", "..."]}}"""

PICKS = """Lecture: {title}
Key concepts: {concepts}

Web search results:
{results}

Task: pick the 3-5 results most useful for teaching this lecture to {audience}.
Refer to results only by their number in [ ]. For each, give ONE short sentence why.
Answer in {language} (JSON keys stay in English).
Reply with only JSON in exactly this format:
{{"picks": [{{"index": 0, "why": "..."}}]}}"""

REVIEW = """Lecture slides:
{overview}

Lesson plan ({duration_min} min for {audience}):
{plan_text}

Automatic check problems: {failed_checks}

Task: review this plan: is the timing realistic, are activities clear, is it grounded in the slides above?
Give at most 4 short issues and at most 3 fixes. A fix replaces one field of one section:
"section" is the section number in [ ] above (1 = first section), "field" is activity, example or title,
"new_value" is ONE short sentence citing slides as [Slide N].
Answer in {language} (JSON keys stay in English). Use only the slide content above.
Reply with only JSON in exactly this format:
{{"issues": ["..."], "fixes": [{{"section": 1, "field": "activity", "new_value": "..."}}]}}"""

EMAIL_INTRO = """Lecture: "{title}"
Key concepts: {concepts}

Write ONE short sentence (at most 20 words) saying what this lecture mainly focuses on,
e.g. "This lecture focuses on how ... and why ...".
It opens an email whose greeting and package description are already written:
do not greet, do not mention the package, plan, attachment or email, use no names or [placeholders].
Answer in {language}. Do not cite slides. Reply with only the sentence."""
