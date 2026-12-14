"""Telegram bot: upload slides -> settings -> lesson package -> preview -> email after confirmation.

Run with:  python bot.py
"""

import asyncio
import functools
import logging
import os
import re
import time
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

from agents.orchestrator import LessonAgent, LessonRequest, _domain, normalize_citations
from llm_backend import LLM_BASE_URL, LLMError
from tools.email_sender import build_email, is_valid_email, send_email
from tools.logger import RUNS_DIR, TraceLogger, latest_run_for_chat, new_run
from tools.slides import SlideError, load_slides
from tools.web_search import search_and_verify

load_dotenv()
ROOT = Path(__file__).resolve().parent
UPLOAD_DIR = ROOT / "data" / "uploads"
MAX_UPLOAD_MB = 20
TG_LIMIT = 4000  # Telegram allows 4096 chars; keep a margin
TOTAL_STEPS = 8  # progress messages sent by LessonAgent.run_all (without "Done!")
ALLOWED = {int(x) for x in re.findall(r"\d+", os.getenv("TELEGRAM_ALLOWED_USERS", ""))}
LANGUAGES = [("English", "English"), ("Armenian", "Armenian"),
             ("Bilingual", "bilingual Armenian/English")]

# chat stages
(IDLE, SLIDES_UPLOADED, ASK_DURATION, ASK_AUDIENCE, ASK_LANGUAGE, ASK_EMAIL,
 RUNNING, PREVIEW, SENT, ERROR) = ("IDLE", "SLIDES_UPLOADED", "ASK_DURATION", "ASK_AUDIENCE",
                                   "ASK_LANGUAGE", "ASK_EMAIL", "RUNNING", "PREVIEW", "SENT", "ERROR")

# Bot events go to the console and runs/bot.log. httpx is kept at WARNING because its
# INFO lines contain the full Telegram URL, which includes the bot token.
RUNS_DIR.mkdir(exist_ok=True)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                    handlers=[logging.StreamHandler(), logging.FileHandler(RUNS_DIR / "bot.log")])
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")

HELP = f"""Commands:
/start - introduction and your Telegram id
/help - this help
/plan - make a lesson package from the uploaded slides (asks for missing settings)
/research [topic] - quick list of 3-5 verified web resources
/status - uploaded file, stage, settings, last error, step times of the latest run
/send - show the email preview again with Confirm/Cancel buttons
/cancel - reset everything for this chat

How it works: send a PDF or PPTX -> answer 4 questions (duration, audience,
language, email) -> wait for the preview -> press "Send email" to send it.

Limitations:
- PDF or PPTX only, max {MAX_UPLOAD_MB} MB
- Only slide text is read: no images, no OCR (scanned slides will not work)
- A local model runs on CPU, so a full package takes about 10 minutes
- Nothing is emailed until you press the "Send email" button"""


# --- helpers ---------------------------------------------------------------
def chat_state(context):
    """Per-chat state with defaults."""
    d = context.chat_data
    d.setdefault("stage", IDLE)
    d.setdefault("running", False)
    return d


def split_text(text, limit=TG_LIMIT):
    """Split text into pieces <= limit chars, preferably at line breaks."""
    parts = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > limit // 2 else limit
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts + [text]


async def send_long(bot, chat_id, text, reply_markup=None):
    """Send a long text in several messages; buttons go on the last one."""
    parts = split_text(text)
    for i, part in enumerate(parts):
        await bot.send_message(chat_id, part, reply_markup=reply_markup if i == len(parts) - 1 else None)


def guarded(func):
    """Only users in TELEGRAM_ALLOWED_USERS may use the bot (if the list is set)."""
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if ALLOWED and (user is None or user.id not in ALLOWED):
            log.warning("Unauthorized access by user %s", user.id if user else "?")
            if update.callback_query:
                await update.callback_query.answer("Not authorized.")
            elif update.effective_message:
                await update.effective_message.reply_text(
                    f"⛔ Not authorized. Your Telegram id is {user.id if user else '?'}.")
            return
        return await func(update, context)
    return wrapper


def send_buttons(run_name):
    """Confirm/Cancel buttons tied to one run, so old previews can't send a new package."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Send email", callback_data=f"send:{run_name}"),
        InlineKeyboardButton("❌ Cancel", callback_data=f"nosend:{run_name}"),
    ]])


def build_preview(agent):
    """Short text preview of the package and the email."""
    st, plan, req = agent.state, agent.state["plan"], agent.req
    strip = lambda t: normalize_citations(t, set())  # citations make the preview too long
    lines = [f"📘 {plan.get('title', '')}",
             f"👥 {req.audience} | ⏱ {req.duration_min} min | 🌐 {req.language}", "",
             "🎯 Objectives:"]
    lines += [f"{i}. {strip(o)}" for i, o in enumerate(plan.get("objectives", []), 1)]
    lines += ["", "🗓 Timed plan:"]
    lines += [f"{a:>3}-{b:<3} {strip(title)}" for a, b, title, _ in agent.timed_rows()]
    checks = st.get("checks", [])
    lines += ["", f"🔗 Web resources: {len(st.get('resources', []))}",
              f"✔️ Checks passed: {sum(c['ok'] for c in checks)}/{len(checks)}", "",
              f"✉️ To: {req.email}", f"Subject: {st['email']['subject']}", ""]
    body = st["email"]["body"].splitlines()
    lines += body[:8] + (["..."] if len(body) > 8 else [])
    lines += ["", "The full package is attached above. Send it by email?"]
    text = "\n".join(lines)
    return text if len(text) <= TG_LIMIT else text[:TG_LIMIT - 60] + "\n...\nSend it by email?"


# --- commands --------------------------------------------------------------
@guarded
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_state(context)
    uid = update.effective_user.id
    log.info("chat %s: /start", update.effective_chat.id)
    await update.message.reply_text(
        "👋 I am a teaching assistant bot. Send me lecture slides and I will prepare a "
        "lesson package: summary, concept map, timed lesson plan with an exercise, "
        "verified web resources and revision notes - and email it after you confirm.\n\n"
        "Example:\n"
        "1. Send Lecture09_RAG.pdf\n"
        "2. /plan, then answer: 60 → 3rd-year CS students → English → you@example.com\n"
        "3. Wait ~10 min, check the preview, press ✅ Send email\n\n"
        f"Your Telegram id: {uid} (put it in TELEGRAM_ALLOWED_USERS in .env)\n"
        "See /help for all commands.")


@guarded
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP)


@guarded
async def cmd_plan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    log.info("chat %s: /plan (stage %s)", update.effective_chat.id, d["stage"])
    if d["running"]:
        await update.message.reply_text("⏳ A plan is already being prepared. Check /status.")
        return
    if not d.get("slides_path"):
        await update.message.reply_text("📎 Please upload your lecture slides first (PDF or PPTX).")
        return
    await ask_next(update, context)


@guarded
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    running = d["running"]
    d.clear()
    d.update(stage=IDLE, running=running, cancelled=running)
    log.info("chat %s: /cancel (running=%s)", update.effective_chat.id, running)
    msg = "🔄 Reset. Upload new slides to start again."
    if running:
        msg += "\nThe current run cannot be stopped mid-way; its result will be discarded."
    await update.message.reply_text(msg)


@guarded
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    lines = [f"📄 File: {Path(d['slides_path']).name} ({d.get('n_slides')} slides)"
             if d.get("slides_path") else "📄 File: none uploaded",
             f"📍 Stage: {d['stage']}" + (" (running)" if d["running"] else ""),
             f"⚙️ Duration: {d.get('duration') or '-'} min | Audience: {d.get('audience') or '-'}",
             f"   Language: {d.get('language') or '-'} | Email: {d.get('email') or '-'}"]
    if d.get("progress_text"):
        lines.append(f"⏳ Progress: {d['progress_text']}")
    if d.get("last_error"):
        lines.append(f"⚠️ Last error: {d['last_error']}")
    run_dir = latest_run_for_chat(update.effective_chat.id)
    if run_dir:
        lines += ["", f"🧾 Latest run: {run_dir.name}", TraceLogger(run_dir).summary()]
    await send_long(context.bot, update.effective_chat.id, "\n".join(lines))


@guarded
async def cmd_send(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    if d["stage"] == PREVIEW and d.get("preview"):
        await send_long(context.bot, update.effective_chat.id, d["preview"],
                        reply_markup=send_buttons(Path(d["run_dir"]).name))
    elif d["stage"] == SENT:
        await update.message.reply_text("✅ This package was already sent. Use /plan for a new one.")
    else:
        await update.message.reply_text("Nothing to send yet. Upload slides and use /plan first.")


@guarded
async def cmd_research(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    topic = " ".join(context.args).strip()
    if not topic and d.get("resources"):  # resources from the last plan run
        lines = [f"{i}. {r['title']}\n{r['url']}" for i, r in enumerate(d["resources"][:5], 1)]
        await update.message.reply_text("🔗 Resources from your lesson package:\n\n" + "\n\n".join(lines),
                                        disable_web_page_preview=True)
        return
    if topic:
        queries = [topic, f"{topic} tutorial", f"{topic} original paper arxiv"]
    elif d.get("slide_titles"):
        # no LLM: the most repeated slide titles are usually the main topics
        titles = [t for t, _ in Counter(d["slide_titles"][1:]).most_common(2)] or d["slide_titles"][:1]
        queries = [f"{t} tutorial" for t in titles] + [f"{titles[0]} original paper arxiv"]
    else:
        await update.message.reply_text("Give a topic, e.g. /research retrieval augmented generation, "
                                        "or upload slides first.")
        return
    await update.message.reply_text("🔎 Searching and checking links...")
    # run in the background so the bot keeps answering other messages
    context.application.create_task(research_task(context, update.effective_chat.id, queries), update=update)


async def research_task(context, chat_id, queries):
    log.info("chat %s: /research %s", chat_id, queries)
    results, errors = await asyncio.to_thread(search_and_verify, queries, 4, 8)
    picked, domains = [], set()
    for r in results:  # at most 1 per domain, max 5
        if _domain(r["url"]) not in domains and len(picked) < 5:
            domains.add(_domain(r["url"]))
            picked.append(r)
    if not picked:
        detail = f"\n({errors[0]})" if errors else ""
        await context.bot.send_message(chat_id, "😕 No verified resources found right now. "
                                                f"Try again later or with another topic.{detail}")
        return
    lines = [f"{i}. {r['title']}\n{r['url']}\n{r['snippet'][:120]}" for i, r in enumerate(picked, 1)]
    await send_long(context.bot, chat_id, "🔗 Verified resources:\n\n" + "\n\n".join(lines))


# --- upload and questions ----------------------------------------------------
@guarded
async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    doc = update.message.document
    chat_id = update.effective_chat.id
    if d["running"]:
        await update.message.reply_text("⏳ Please wait until the current plan is finished.")
        return
    name = doc.file_name or "slides"
    ext = Path(name).suffix.lower()
    if ext not in (".pdf", ".pptx"):
        await update.message.reply_text("Please send a PDF or PPTX file.")
        return
    if doc.file_size and doc.file_size > MAX_UPLOAD_MB * 1024 * 1024:
        await update.message.reply_text(f"The file is too large (max {MAX_UPLOAD_MB} MB).")
        return

    path = UPLOAD_DIR / str(chat_id) / re.sub(r"[^\w.-]", "_", Path(name).name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tg_file = await doc.get_file()
    await tg_file.download_to_drive(path)
    log.info("chat %s: uploaded %s (%s bytes)", chat_id, path.name, doc.file_size)
    try:
        slides = await asyncio.to_thread(load_slides, path)
    except SlideError as e:
        d.update(stage=ERROR, last_error=str(e))
        await update.message.reply_text(f"⚠️ {e}")
        return

    # new deck: forget old settings and results
    for key in ("duration", "audience", "language", "email", "preview", "resources", "run_dir", "last_error"):
        d.pop(key, None)
    d.update(stage=SLIDES_UPLOADED, slides_path=str(path), n_slides=len(slides),
             slide_titles=[s["title"] for s in slides])
    await update.message.reply_text(f"✅ Got {len(slides)} slides: {slides[0]['title']}")
    await ask_next(update, context)


async def ask_next(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ask the next missing setting, or start the run when all are known."""
    d = chat_state(context)
    msg = update.effective_message
    if d.get("duration") is None:
        d["stage"] = ASK_DURATION
        await msg.reply_text("⏱ How long is the class, in minutes? (10-240)")
    elif not d.get("audience"):
        d["stage"] = ASK_AUDIENCE
        await msg.reply_text("👥 Who is the audience? (e.g. 3rd-year CS students)")
    elif not d.get("language"):
        d["stage"] = ASK_LANGUAGE
        buttons = [[InlineKeyboardButton(label, callback_data=f"lang:{i}")
                    for i, (label, _) in enumerate(LANGUAGES)]]
        await msg.reply_text("🌐 Which language?", reply_markup=InlineKeyboardMarkup(buttons))
    elif not d.get("email"):
        d["stage"] = ASK_EMAIL
        await msg.reply_text("✉️ Which email address should receive the package?")
    else:
        await start_run(update, context)


@guarded
async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    text = update.message.text.strip()
    stage = d["stage"]
    if stage == ASK_DURATION:
        if not text.isdigit() or not 10 <= int(text) <= 240:
            await update.message.reply_text("Please send a number of minutes between 10 and 240.")
            return
        d["duration"] = int(text)
    elif stage == ASK_AUDIENCE:
        if len(text) < 2:
            await update.message.reply_text("Please describe the audience in a few words.")
            return
        d["audience"] = text[:200]
    elif stage == ASK_LANGUAGE:
        match = [v for label, v in LANGUAGES if text.lower() in (label.lower(), v.lower())]
        if not match:
            await update.message.reply_text("Please choose a language with the buttons above.")
            return
        d["language"] = match[0]
    elif stage == ASK_EMAIL:
        if not is_valid_email(text):
            await update.message.reply_text("That does not look like an email address. Please try again.")
            return
        d["email"] = text
    else:
        await update.message.reply_text("Send me slides (PDF/PPTX) or see /help.")
        return
    await ask_next(update, context)


@guarded
async def on_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    d = chat_state(context)
    if d["stage"] != ASK_LANGUAGE:
        await query.edit_message_reply_markup(reply_markup=None)
        return
    label, value = LANGUAGES[int(query.data.split(":")[1])]
    d["language"] = value
    await query.edit_message_text(f"🌐 Language: {label}")
    await ask_next(update, context)


# --- the run ---------------------------------------------------------------
async def start_run(update: Update, context: ContextTypes.DEFAULT_TYPE):
    d = chat_state(context)
    if d["running"]:
        await update.effective_message.reply_text("⏳ A plan is already being prepared.")
        return
    d.update(running=True, cancelled=False, stage=RUNNING, last_error=None)
    context.application.create_task(run_pipeline(context, update.effective_chat.id), update=update)


async def run_pipeline(context: ContextTypes.DEFAULT_TYPE, chat_id):
    """Run LessonAgent.run_all in a worker thread and keep one progress message updated."""
    d = chat_state(context)
    req = LessonRequest(d["duration"], d["audience"], d["language"], d["email"])
    slides = Path(d["slides_path"])
    slides_file = str(slides.relative_to(ROOT)) if slides.is_relative_to(ROOT) else str(slides)
    run_dir = new_run({"slides_file": slides_file, "chat_id": chat_id,
                       "duration_min": req.duration_min, "audience": req.audience, "language": req.language})
    tracer = TraceLogger(run_dir)
    tracer.log("bot_run_started", "ok", detail=run_dir.name)
    log.info("chat %s: run %s started", chat_id, run_dir.name)

    loop = asyncio.get_running_loop()
    start = time.monotonic()
    progress = {"n": 0, "text": "Starting..."}
    status_msg = await context.bot.send_message(chat_id, "⏳ Starting... (this takes about 10 minutes)")

    def elapsed():
        s = int(time.monotonic() - start)
        return f"{s // 60}m {s % 60:02d}s"

    async def show():
        text = f"⏳ {progress['n']}/{TOTAL_STEPS} {progress['text']} (elapsed {elapsed()})"
        d["progress_text"] = text
        try:
            await status_msg.edit_text(text)
        except TelegramError:
            pass  # e.g. "message is not modified"

    def on_progress(text):  # called from the worker thread
        if text == "Done!":
            return
        progress["n"] += 1
        progress["text"] = text
        asyncio.run_coroutine_threadsafe(show(), loop)

    async def ticker():  # refresh the elapsed time during long steps
        while True:
            await asyncio.sleep(60)
            await show()

    agent = LessonAgent(d["slides_path"], req, tracer, progress=on_progress)
    tick = asyncio.create_task(ticker())
    try:
        await asyncio.to_thread(agent.run_all)
    except (LLMError, SlideError) as e:
        friendly = (f"⚠️ The local language model failed: {e}\n"
                    f"Is llama-server running at {LLM_BASE_URL}? Fix it and use /plan to try again."
                    if isinstance(e, LLMError) else f"⚠️ {e}")
        await finish_error(context, chat_id, d, status_msg, friendly, str(e))
        return
    except Exception as e:
        log.exception("chat %s: run %s crashed", chat_id, run_dir.name)
        await finish_error(context, chat_id, d, status_msg,
                           f"⚠️ Something went wrong: {type(e).__name__}. Use /plan to try again.",
                           f"{type(e).__name__}: {e}")
        return
    finally:
        tick.cancel()
        d["running"] = False
        d.pop("progress_text", None)

    if d.pop("cancelled", False):
        tracer.log("bot_run_discarded", "ok", detail="cancelled by user")
        await status_msg.edit_text(f"🗑 Run finished after {elapsed()} but was cancelled; result discarded.")
        return

    preview = build_preview(agent)
    d.update(stage=PREVIEW, run_dir=str(run_dir), preview=preview, package=agent.state["markdown"],
             package_path=agent.state["package_path"], email_subject=agent.state["email"]["subject"],
             email_body=agent.state["email"]["body"], resources=agent.state.get("resources", []))
    await status_msg.edit_text(f"✅ Done in {elapsed()}.")
    with open(agent.state["package_path"], "rb") as f:
        await context.bot.send_document(chat_id, f, filename="lesson_package.md",
                                        caption="📦 Full lesson package (Markdown)")
    await send_long(context.bot, chat_id, preview, reply_markup=send_buttons(run_dir.name))
    tracer.log("bot_preview_sent", "ok")
    log.info("chat %s: run %s finished, preview sent", chat_id, run_dir.name)


async def finish_error(context, chat_id, d, status_msg, friendly, error):
    d.update(stage=ERROR, last_error=error[:300])
    log.warning("chat %s: run failed: %s", chat_id, error[:300])
    try:
        await status_msg.edit_text("❌ Failed.")
    except TelegramError:
        pass
    await context.bot.send_message(chat_id, friendly[:TG_LIMIT])


# --- confirmation & email ----------------------------------------------------
@guarded
async def on_send_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """The ONLY place where an email is sent: after the user presses '✅ Send email'."""
    query = update.callback_query
    await query.answer()
    d = chat_state(context)
    action, run_name = query.data.split(":", 1)
    chat_id = update.effective_chat.id
    await query.edit_message_reply_markup(reply_markup=None)  # no double clicks

    if d["stage"] != PREVIEW or not d.get("run_dir") or Path(d["run_dir"]).name != run_name:
        await context.bot.send_message(chat_id, "This preview is no longer active. See /status.")
        return
    tracer = TraceLogger(d["run_dir"])
    if action == "nosend":
        tracer.log("bot_email", "cancelled")
        await context.bot.send_message(chat_id, "❌ Not sent. Use /send to see the preview again "
                                                "or /plan to make a new package.")
        return

    await context.bot.send_message(chat_id, f"📤 Sending to {d['email']}...")
    msg = build_email(d["email"], d["email_subject"], d["email_body"],
                      "lesson_package.md", d["package"])
    ok, err = await asyncio.to_thread(send_email, msg)
    if ok:
        d["stage"] = SENT
        tracer.log("bot_email", "ok")
        log.info("chat %s: email sent for %s", chat_id, run_name)
        await context.bot.send_message(chat_id, f"✅ Email sent to {d['email']}.")
    else:
        d["last_error"] = err
        tracer.log("bot_email", "error", error=err)
        log.warning("chat %s: email failed: %s", chat_id, err)
        await context.bot.send_message(chat_id, f"⚠️ Email not sent: {err}\nFix it and use /send to try again.")


@guarded
async def on_other(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("Please send slides as a PDF or PPTX file (as a document).")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.error("Unhandled error", exc_info=context.error)
    if isinstance(update, Update) and update.effective_chat:
        try:
            await context.bot.send_message(update.effective_chat.id, "⚠️ Unexpected error. Try again or /cancel.")
        except TelegramError:
            pass


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing in .env")
    if not ALLOWED:
        log.warning("TELEGRAM_ALLOWED_USERS is empty: anyone can use this bot.")
    app = Application.builder().token(token).build()
    for name, handler in [("start", cmd_start), ("help", cmd_help), ("plan", cmd_plan),
                          ("research", cmd_research), ("status", cmd_status),
                          ("send", cmd_send), ("cancel", cmd_cancel)]:
        app.add_handler(CommandHandler(name, handler))
    app.add_handler(CallbackQueryHandler(on_language, pattern=r"^lang:\d$"))
    app.add_handler(CallbackQueryHandler(on_send_choice, pattern=r"^(send|nosend):"))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(MessageHandler(~filters.COMMAND, on_other))
    app.add_error_handler(on_error)
    log.info("Bot started (allowed users: %s)", len(ALLOWED) or "everyone")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
