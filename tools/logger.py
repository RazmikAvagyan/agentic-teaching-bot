"""Run folders (runs/run_001/, ...) and a per-run trace log (trace.jsonl)."""

import json
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"
ICONS = {"ok": "✅", "error": "❌"}


def _run_number(path):
    """3 for 'run_003', None for other names."""
    m = re.fullmatch(r"run_(\d+)", path.name)
    return int(m.group(1)) if m else None


def new_run(info, runs_dir=RUNS_DIR):
    """Create the next free runs/run_NNN/ folder, write info.json, return its path."""
    runs_dir = Path(runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    numbers = [n for n in (_run_number(p) for p in runs_dir.iterdir()) if n is not None]
    n = max(numbers, default=0) + 1
    while True:  # mkdir without exist_ok so two runs can never share a folder
        run_dir = runs_dir / f"run_{n:03d}"
        try:
            run_dir.mkdir()
            break
        except FileExistsError:
            n += 1
    info = {"started_at": datetime.now().isoformat(timespec="seconds"), **info}
    (run_dir / "info.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    return run_dir


def latest_run_for_chat(chat_id, runs_dir=RUNS_DIR):
    """Newest run folder whose info.json has this chat_id, or None."""
    runs_dir = Path(runs_dir)
    if not runs_dir.is_dir():
        return None
    runs = sorted((p for p in runs_dir.iterdir() if _run_number(p) is not None),
                  key=_run_number, reverse=True)
    for run_dir in runs:
        try:
            info = json.loads((run_dir / "info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(info.get("chat_id")) == str(chat_id):
            return run_dir
    return None


class TraceLogger:
    """Appends step records for one run to <run_dir>/trace.jsonl."""

    def __init__(self, run_dir):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.run_dir / "trace.jsonl"

    def log(self, step, status, duration_s=None, detail=None, error=None):
        """Append one record to the log file."""
        record = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "step": step,
            "status": status,
            "duration_s": round(duration_s, 2) if duration_s is not None else None,
            "detail": detail,
            "error": error,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    @contextmanager
    def step(self, name):
        """Time a block; log 'ok', or log 'error' and re-raise."""
        start = time.perf_counter()
        try:
            yield
        except Exception as e:
            self.log(name, "error", time.perf_counter() - start, error=f"{type(e).__name__}: {e}")
            raise
        self.log(name, "ok", time.perf_counter() - start)

    def records(self):
        """Read all records of this run."""
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def summary(self):
        """Short text for /status: last 10 steps and total time."""
        recs = self.records()
        if not recs:
            return "No steps logged yet."
        lines = []
        for r in recs[-10:]:
            icon = ICONS.get(r["status"], "•")
            dur = f" ({r['duration_s']:.1f}s)" if r["duration_s"] is not None else ""
            err = f" - {r['error']}" if r["error"] else ""
            lines.append(f"{icon} {r['step']}{dur}{err}")
        total = sum(r["duration_s"] or 0 for r in recs)
        lines.append(f"Total time: {total:.1f}s over {len(recs)} steps")
        return "\n".join(lines)


if __name__ == "__main__":
    import tempfile

    # Demo in a temporary folder so it does not create a real runs/run_NNN/.
    with tempfile.TemporaryDirectory() as tmp:
        run_dir = new_run({"chat_id": "cli", "slides_file": "demo.pdf"}, runs_dir=tmp)
        tracer = TraceLogger(run_dir)
        with tracer.step("load_slides"):
            time.sleep(0.3)
        try:
            with tracer.step("summary"):
                time.sleep(0.2)
                raise ValueError("LLM returned empty text")
        except ValueError:
            pass
        print(tracer.summary())
        print(f"\nRun folder: {run_dir.name}, latest for 'cli': {latest_run_for_chat('cli', tmp).name}")
