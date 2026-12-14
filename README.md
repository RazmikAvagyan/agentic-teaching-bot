# Agentic Telegram Teaching Assistant

A Telegram bot that turns lecture slides into a ready-to-use **lesson-planning package**.
The teacher uploads a PDF (or PPTX), answers four short questions, checks a preview and
then, only after pressing a button, receives the package by email.

Everything runs locally: the language model is a small Qwen3 model served by
llama.cpp on the CPU, so no slide content is sent to a cloud LLM.

## Demo

- Demo video: [demo/demo_video.mp4](https://github.com/RazmikAvagyan/agentic-teaching-bot/blob/main/demo/demo_video.mp4)
- Report: [REPORT.pdf](REPORT.pdf)

## What the package contains

- **Summary** of the lecture (5-8 sentences)
- **Learning objectives** (3-5)
- **Concept map**: up to 8 key concepts with the slides they come from, plus prerequisites
- **Timed lesson plan** as a table (start-end minute, section, activity, slides). The minutes always
  add up exactly to the requested duration, with an exercise and a final *Recap & Q&A*
- **Exercise** with instructions
- **Web resources**: 3-5 verified links, each with a one-sentence reason (at most one per website,
  including a search for the original paper)
- **Revision notes**: automatic checks (✅/❌) plus a review by the LLM, with its fixes applied
- **Grounding legend**: `[Slide N]` = taken from the slides, `[Web K]` = taken from a web source

## Features

- Upload, then 4 questions asked one at a time (duration, audience, language, email), then a
  progress message that updates live, then a preview with **✅ Send email / ❌ Cancel** buttons
- **The email is never sent without a button press**. The buttons belong to one run, so an
  old preview cannot send a newer package
- Grounded output: slide numbers that do not exist are removed, and citations like
  `[Slide 4, 7]` or `[Slide 42-45]` are split into single `[Slide N]` tags
- Web links come **only from real search results** and every URL is checked with an HTTP request.
  The LLM picks results by number, so it cannot invent a URL
- Access control with `TELEGRAM_ALLOWED_USERS`
- Clear error messages: unsupported or corrupt file, scanned PDF without text, LLM server down,
  web search failure (the run continues), SMTP errors

**Bonus features**

- **PPTX support** in addition to PDF
- **Armenian and bilingual Armenian/English** output (the content and the email template)
- **Markdown attachment**: the full package is sent as `lesson_package.md` in Telegram and by email
- **Run traces**: each run gets `runs/run_NNN/` with `trace.jsonl` (every step with its status and
  duration), `package.md` and `info.json`. `/status` shows the step times of the latest run

## Architecture

```
 Telegram user
      │  PDF/PPTX, answers, button presses
      ▼
 bot.py  ── session state per chat (context.chat_data):
      │     stage, slides, settings, preview, last error, running flag
      │     long work runs in a background task / worker thread
      ▼
 agents/orchestrator.py  (LessonAgent)
      │   load → summary → concepts → plan → research → revise → render → email draft
      │   Python checks: timing fix, slide-number cleanup, citation normalization
      │
      ├── tools/slides.py        PDF/PPTX text (PyMuPDF, python-pptx), chunks, BM25 retrieval
      ├── tools/web_search.py    ddgs search + URL verification (httpx)
      ├── tools/email_sender.py  SMTP + STARTTLS, Markdown attachment
      ├── tools/logger.py        run folders, trace.jsonl, latest_run_for_chat
      │
      ▼
 llm_backend.py  ── OpenAI-compatible /chat/completions (httpx, 600 s timeout)
      │
      ▼
 local LLM: llama.cpp llama-server (Qwen3-4B-Instruct-2507 Q4_K_M), or vLLM
```

Prompts are kept in `agents/prompts.py`. They are short because the CPU generates only a few
tokens per second. Every prompt starts with the same compact slide overview (one line per
slide), so llama.cpp can reuse its prompt cache between steps. The plan prompt also gets
the top BM25 slide excerpts for each concept.

## Setup

Requirements: Python 3.10+, about 3 GB of free RAM for the model, a Telegram account and a Gmail account.

1. **Get the code and create a virtual environment**
   ```bash
   cd agentic-teaching-bot
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Create a Telegram bot**: open [@BotFather](https://t.me/BotFather), send `/newbot`, choose a
   name and a username, and copy the token it gives you.

3. **Create a Gmail App Password** (needed for SMTP; your normal password will not work):
   turn on 2-Step Verification for your Google account, then go to
   *Google Account → Security → App passwords*, create one and copy the 16-character password.

4. **Create `.env`** from the template and fill in your values:
   ```bash
   cp .env.example .env
   ```
   | Variable | Meaning |
   |---|---|
   | `TELEGRAM_BOT_TOKEN` | token from BotFather |
   | `TELEGRAM_ALLOWED_USERS` | comma-separated Telegram user ids allowed to use the bot (empty = everyone) |
   | `LLM_BASE_URL` | OpenAI-compatible endpoint, default `http://localhost:8080/v1` |
   | `LLM_MODEL` | model name sent to the server |
   | `SMTP_HOST`, `SMTP_PORT` | `smtp.gmail.com`, `587` |
   | `SMTP_USER` | your Gmail address (also the sender) |
   | `SMTP_PASSWORD` | the Gmail App Password |
   | `EMAIL_FROM_NAME` | optional sender name, default "Teaching Assistant Bot" |

   To find your Telegram id, start the bot and send `/start`: the reply shows it. Put it in
   `TELEGRAM_ALLOWED_USERS` and restart the bot. `.env` is listed in `.gitignore`, so never commit it.

## LLM backend

| | |
|---|---|
| Model | Qwen3-4B-Instruct-2507 |
| Quantization | Q4_K_M (GGUF, from `unsloth/Qwen3-4B-Instruct-2507-GGUF`) |
| Context | 8192 tokens |
| Server | llama.cpp `llama-server`, CPU only, 6 threads |

Start it from the folder that contains the llama.cpp build (the model is downloaded on the first run):

```bash
./llama-b13171/llama-server -hf unsloth/Qwen3-4B-Instruct-2507-GGUF:Q4_K_M -c 8192 --port 8080 -t 6 -np 1
```

Check that it runs: `curl http://localhost:8080/v1/models`

**Switching to vLLM** (for example on a machine with a GPU): the bot only talks to an OpenAI-compatible
API, so you only need to change two lines in `.env`:

```bash
vllm serve Qwen/Qwen3-4B-Instruct-2507 --max-model-len 8192 --port 8000
```
```
LLM_BASE_URL=http://localhost:8000/v1
LLM_MODEL=Qwen/Qwen3-4B-Instruct-2507
```

## Running

**The bot** (with the LLM server already running):
```bash
python bot.py
```
Then, in Telegram: send a PDF → answer the questions → wait for the preview → press **✅ Send email**.

**The pipeline from the command line** (no Telegram, no email sent):
```bash
python -m agents.orchestrator data/Lecture09_RAG.pdf
```
This creates a new `runs/run_NNN/`, copies the package to `examples/sample_output.md`, and prints
the email preview and the time of each step.

**The tools on their own**:
```bash
python llm_backend.py                                    # one test question to the LLM
python -m tools.slides data/Lecture09_RAG.pdf "dense retrieval"
python -m tools.web_search "retrieval augmented generation tutorial"
python -m tools.email_sender you@example.com             # asks "Send? (y/n)" first
```

**Tests** (fake LLM, fake search and fake SMTP: no network and no model needed):
```bash
python -m pytest
```

## Bot commands

| Command | What it does |
|---|---|
| `/start` | Introduction, an example of the flow, and your Telegram id |
| `/help` | Commands and limitations |
| `/plan` | Start the workflow: asks for missing settings, then builds the package |
| `/research [topic]` | Quick list of 3-5 verified web resources: from the last package, the topic, or the slide titles |
| `/status` | Uploaded file, current stage, settings, last error, step times of the latest run |
| `/send` | Show the preview again with the Confirm/Cancel buttons (nothing is sent without a press) |
| `/cancel` | Reset the chat (a run in progress finishes, but its result is discarded) |

Uploading a new file at any time starts a new session with that deck.

## Project structure

```
agentic-teaching-bot/
├── bot.py                  Telegram bot: handlers, chat state, progress, preview, confirmation
├── llm_backend.py          generate() / generate_json() for the OpenAI-compatible LLM server
├── agents/
│   ├── orchestrator.py     LessonAgent: all pipeline steps, checks, Markdown rendering, email draft
│   └── prompts.py          all LLM prompts
├── tools/
│   ├── slides.py           load_slides, chunk_slides, SlideRetriever (BM25), deck_overview
│   ├── web_search.py       search_web, verify_url, search_and_verify
│   ├── email_sender.py     is_valid_email, build_email, send_email
│   └── logger.py           new_run, TraceLogger, latest_run_for_chat
├── tests/                  pytest suite (fake LLM, no network)
├── examples/
│   └── sample_output.md    a package generated from Lecture09_RAG.pdf
├── data/                   lecture slides; uploads go to data/uploads/<chat_id>/ (not committed)
├── runs/                   run_NNN/ folders and bot.log (not committed)
├── requirements.txt
├── pytest.ini
└── .env.example            template for .env
```

## Limitations

- **Speed**: the model runs on a CPU, so a full package takes about 10 minutes (the plan step alone takes about 4).
  Only one run per chat at a time, and a run cannot be stopped mid-way.
- **Text only**: only the text on the slides is used. Images, diagrams and formulas drawn as images are
  ignored, and scanned slides (no text layer) are rejected because there is no OCR.
- **Files**: PDF or PPTX only, at most 20 MB (Telegram's bot download limit). Old `.ppt` files are not supported.
- **Model quality**: a 4B model can still produce generic activities or imprecise citations. The Python
  checks fix timing and invalid slide numbers, but the teacher should review the preview.
- **Context**: the model sees only a compact overview of each slide (about 6000 characters in total) plus
  retrieved excerpts, not the full text of long decks.
- **Web search** uses free search engines through `ddgs`, which sometimes fail or return few results.
  The package is then created without web resources and the error is noted in it.
- **State in memory**: chat sessions are lost when the bot restarts (run folders on disk are kept).
- **Email**: tested with Gmail SMTP and an App Password. Other providers need their own `SMTP_HOST`/`SMTP_PORT`.
