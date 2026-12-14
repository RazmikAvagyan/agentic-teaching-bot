# Agentic Telegram Teaching Assistant

**Razmik Avagyan** · Natural Language Processing · Bonus homework report

Code: https://github.com/RazmikAvagyan/agentic-teaching-bot  
Demo video: https://github.com/RazmikAvagyan/agentic-teaching-bot/blob/main/demo/demo_video.mp4

## 1. The idea

The goal of this homework was a Telegram bot that helps a lecturer get ready for a class. You send it your lecture
slides, answer a few questions, and it gives you back a lesson-planning package: a summary of the lecture, learning
objectives, a concept map with prerequisites, a timed plan with an exercise and a recap at the end, a few web
resources with working links, and some revision notes. At the end it shows a preview and emails the package to you,
but only if you press the "Send email" button. Everything runs on my own laptop with a local language model.

Here is how a real test run went. I typed `/start`, sent `Lecture09_RAG.pdf`, and the bot replied
"Got 66 slides". Then it asked me, one question at a time, how long the class is, who the students are, which
language I want (English, Armenian or both, as buttons) and where to send the email. While it was working, it kept
editing one message like "⏳ 4/8 Planning the lesson... (elapsed 4m 10s)" so I could see it was still alive. After about
ten minutes I got the package as a Markdown file plus a short preview with two buttons. I pressed "Send email", and the
email with the attachment arrived in my Gmail.

## 2. Architecture

I kept the design simple: a small state machine for the chat and a fixed list of agent steps. The assignment says a
simple finite-state design is fine, and I found it much easier to debug than a free agent loop, especially with a
small model that sometimes goes off track.

The code has four layers. `bot.py` only talks to Telegram: it handles commands, stores each chat's state, asks the
questions, shows progress and the preview, and is the only place that can send an email. The heavy work runs in a
background thread, so the bot keeps answering (for example `/status`) during a run. `agents/orchestrator.py` has the
`LessonAgent`, which runs the steps in order and checks the model's answers in Python. The tools live in `tools/`, one
file each, and `llm_backend.py` is a small client for the model server.

Each chat moves through these stages: IDLE, then SLIDES_UPLOADED after a good file, then one stage per question
(duration, audience, language, email), then RUNNING, then PREVIEW, and finally SENT after the email goes out. A bad
answer keeps the bot on the same question. A failed run goes to ERROR, and `/plan` can start again with the same
settings. `/cancel` resets everything, and only one run per chat is allowed at a time.

The agent itself does eight steps, and each one is timed and saved in a trace file:

1. **Load**: read the slide text, cut it into chunks of up to 120 words and build a BM25 index.
2. **Summary**: 5 to 8 sentences, each claim tagged with `[Slide N]`.
3. **Concepts**: up to 8 key concepts with their slide numbers, plus prerequisites (JSON).
4. **Plan**: the timed lesson plan with objectives, activities, examples and an exercise (JSON).
5. **Research**: the model writes 3 search queries, the search tool finds and checks links, and the model picks the
   best ones.
6. **Revise**: five checks in Python, then one review by the model, whose fixes are applied.
7. **Render**: build the final Markdown package.
8. **Email draft**: a fixed template plus one short sentence from the model about what the lecture focuses on.

## 3. Tools

**Slides.** PDFs are read with PyMuPDF and PPTX files with python-pptx. If the file has the wrong type, is broken, or
has no text at all (for example scanned slides), the tool raises a clear error that the bot shows to the user. For
retrieval I used BM25 instead of embeddings. It needs no extra model, it is instant on a CPU, and lecture slides use
the same technical words as the concept names, so keyword search works well here.

**Web search.** I used the `ddgs` package. It skips social media sites, tries once more if a search fails, and then
opens every link to make sure it actually works (status below 400). If search fails completely, the run does not
crash; the package just says that no verified resources were found.

**Email.** The tool checks that the address looks valid, attaches the package as a `.md` file and sends it through
Gmail's SMTP server with an App Password. It never throws an error at the bot; it returns either "ok" or a short
message explaining what went wrong.

**Logging.** Every run gets its own folder, `runs/run_001`, `runs/run_002` and so on, with the trace, the package and
the run settings. `/status` reads this folder, which is how the user can see how long each step took.

## 4. Model choice

I used **Qwen3-4B-Instruct-2507** in GGUF format (Q4_K_M), served by llama.cpp's `llama-server` with an 8K context:

`llama-server -hf unsloth/Qwen3-4B-Instruct-2507-GGUF:Q4_K_M -c 8192 --port 8080 -t 6 -np 1`

The main reason is my hardware. My laptop has an Intel CPU and no GPU, so I needed a small
model. A 4B model in 4-bit fits easily and generates about 7 tokens per second. Qwen3 also supports Armenian,
which I needed for the Armenian and bilingual options. I picked the "Instruct" version on purpose, because the
thinking version writes long hidden reasoning before every answer, which would make each run several times slower on
a CPU. In my two full runs, every JSON answer from the model was usable.

My code only talks to the standard OpenAI-style API, so switching to vLLM needs no code changes, just a different
`LLM_BASE_URL` and `LLM_MODEL` in `.env`. I could not test vLLM myself because I don't have a GPU.

## 5. Prompts

Since the model is small and slow, most of my prompt work was about keeping things short and checking the output.

First, every step has its own token limit (from 150 to 1500), and the plan prompt asks for "one short sentence" per
item. On a CPU, every saved token matters. Second, all structured steps ask for JSON. If the answer can't be parsed,
the model gets one more try, and after that the bot stops with a clear error instead of guessing.

Third, the prompts tell the model to use only the slides and to put `[Slide N]` after every claim. The package ends
with a short legend explaining what `[Slide N]` and `[Web K]` mean.

The biggest problem was the 8K context. The RAG lecture is about 13,400 characters, which is too much together with
the instructions and the answer. So instead of the full text, the model gets a short overview with one line per slide
(at most 6,000 characters), and for the plan step it also gets the most relevant BM25 chunks for each concept. I put
the overview at the start of every prompt so llama.cpp can reuse its cache between steps.

Finally, I don't trust the model with things Python can do better. Python makes the minutes add up to the class
length (in one run the model's plan added up to 64 minutes instead of 75), always keeps 3 to 5 minutes for the
recap, removes slide numbers that don't exist, and drops examples that just repeat the activity. For web resources,
the model only chooses results by their number, so every link is copied from a real search result and can't be made
up. I also allow only one link per website.

## 6. Safety

The bot token and the email password are only in `.env`, which is in `.gitignore`. I noticed that the `httpx` library
logs full Telegram URLs, which include the token, so I turned its logging down to warnings only. Only Telegram users
listed in `TELEGRAM_ALLOWED_USERS` can use the bot; others get "Not authorized". For the email, the Send button
carries the id of its run and disappears after one press, so an old preview or a double click can't send anything.

## 7. Evaluation

**Full run.** I tested the whole flow in Telegram with `Lecture09_RAG.pdf` (66 slides), a 75-minute class for
"3rd-year CS students" in English. The run took about 10 minutes, and the email was sent only
after I pressed the button. All five checks passed: the minutes added up to 75, there was an exercise,
5 objectives, slide citations in every section, and 4 web resources. The email arrived in Gmail with the package
attached, and the package itself is in `examples/sample_output.md`. I also tried
`/research retrieval augmented generation`, which returned 5 working links from 5 different sites (Wikipedia, AWS,
GeeksforGeeks, IBM and Microsoft Learn), and `/status`, which showed the step times of that run.

**Grounding.** To check whether the package really comes from the slides, I wrote a small script
(`eval/grounding_check.py`). For each sentence with a `[Slide N]` tag, it measures how many of its important words
also appear on the cited slides. Out of 30 cited sentences, 23 (76.7%) had an overlap of at least 0.3, and the average
was 0.43. The summary was the best grounded part (0.50) and the recap the weakest (0.32). No citation pointed to a slide
that doesn't exist, and all 4 web links still worked when I checked them again.

Looking at single sentences was more interesting than the average. A good one: "Modern retrievers use dual encoders
or cross-attention and are trained with contrastive loss or inverse cloze tasks [Slide 21] [Slide 22] [Slide 23]" (0.82). A real mistake:
an exercise about TF-IDF and the words "car" and "automobile" cited slides 18–19, but TF-IDF is on slide 13 and
"automobile" isn't in the lecture at all (0.17). And a false alarm: "RETRO and RETRO++ achieve high performance with minimal
parameter overhead [Slide 51]" scored only 0.08, although slide 51 says "Much better parameter-efficiency with
RETRO!". It means the same thing in different words. So a low score can be a real error, but it can also just show
that a word-based metric is too simple.

**Failure tests.** I have 42 automated tests (pytest) that use a fake model, fake search and fake email, so they run in
under a second without internet. All of them pass. I also tried the most important failures by hand in Telegram:

| What I tried | What the bot did |
|---|---|
| Sent a `.ipynb` file | "Please send a PDF or PPTX file." |
| Sent a 25.8 MB PDF | "The file is too large (max 20 MB)." |
| Typed `abc` as the email | "That does not look like an email address. Please try again." Nothing was sent. |
| Stopped llama-server, then started a run | "The local language model failed: Cannot connect to the LLM server ... use /plan to try again." |
| Web search failing | In my Telegram run, two of the three search engines were blocked, and the run simply continued with the third. The pytest version checks that the package says "No verified web resources found". |

Scanned PDFs and broken files are covered by pytest. The allowlist was only tested with a small script, not with a
real second Telegram account.

**Speed.** On my laptop (about 7 tokens per second) a full package takes about **10 minutes**: 9.4 minutes
for a 60-minute class and 10.5 minutes for a 75-minute class. Almost all of that is the model. The plan step alone takes
about 4.5 minutes, then the concept map (2 min), the review (1.5 min), the summary (1 min) and the research (1 min).
Reading the slides, building the package and drafting the email take only a few seconds together.

## 8. Limitations and next steps

The biggest problem is speed. Ten minutes is fine for preparing a class, but it is too slow to try many settings. A GPU
with vLLM would fix most of this, and I could also send the plan to the user part by part.

The small model makes some mistakes that I could see in the grounding check: sometimes a wrong slide number, an
example that is not from the lecture, or a generic activity. A bigger model or a second pass that rewrites low-score
sentences would help. The bot also only reads text, so diagrams and images in the slides are ignored, and scanned
slides don't work. OCR or a vision model would be the next step.

Free web search was less reliable than I expected. In my real run, two of the three search engines were blocked, and
no arXiv paper made it into the final list. A paid search API or searching arXiv directly would be more stable. The
chat state is only kept in memory, so it is lost if the bot restarts; PTB's `PicklePersistence` or SQLite would fix
that. Finally, I did not test the Armenian output with a native speaker, vLLM on a real GPU, or the allowlist with a
second account.

As extras I added PPTX support, Armenian and bilingual output, the Markdown attachment in Telegram and email, and the
per-run traces with `/status` and a latency script.
