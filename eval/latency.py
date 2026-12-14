"""Latency report: per-step times of every run in runs/*/trace.jsonl, plus hardware and backend.

Usage: python -m eval.latency [--measure]
--measure sends one short request to the LLM server and reports llama.cpp's own
prompt / generation speed (tokens per second).
"""

import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

RUNS = Path(__file__).resolve().parent.parent / "runs"
STEPS = ["load", "summary", "concepts", "plan", "research", "revise", "render", "email_draft"]


def sysctl(name):
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True).stdout.strip()
    except OSError:
        return "?"


def hardware():
    mem = sysctl("hw.memsize")
    ram = f"{int(mem) / 2**30:.0f} GB" if mem.isdigit() else "?"
    return [f"CPU:   {sysctl('machdep.cpu.brand_string')}",
            f"Cores: {sysctl('hw.physicalcpu')} physical, {sysctl('hw.logicalcpu')} logical",
            f"RAM:   {ram}",
            f"OS:    macOS {platform.mac_ver()[0]} ({platform.machine()})"]


def backend(measure):
    load_dotenv()
    base = os.getenv("LLM_BASE_URL", "http://localhost:8080/v1").rstrip("/")
    lines = [f"LLM endpoint: {base}"]
    try:
        models = httpx.get(f"{base}/models", timeout=5).json()
        lines.append(f"Served model: {models['data'][0]['id'] if 'data' in models else models['models'][0]['name']}")
    except Exception as e:
        lines.append(f"Served model: unknown (server not reachable: {type(e).__name__})")
        return lines
    if measure:
        body = {"model": os.getenv("LLM_MODEL", ""), "temperature": 0, "max_tokens": 128,
                "messages": [{"role": "user", "content": "Explain BM25 in about 80 words."}]}
        start = time.time()
        r = httpx.post(f"{base}/chat/completions", json=body, timeout=600).json()
        t = r.get("timings", {})
        lines.append(f"Speed test (1 request, {r['usage']['completion_tokens']} output tokens, "
                     f"{time.time() - start:.1f} s wall):")
        if t:
            if t["prompt_n"] >= 50:
                lines.append(f"  prompt processing: {t['prompt_per_second']:.1f} tok/s ({t['prompt_n']} tokens)")
            else:  # short or cached prompt: the rate would be meaningless
                lines.append(f"  prompt processing: not measured (only {t['prompt_n']} new prompt tokens)")
            lines.append(f"  generation:        {t['predicted_per_second']:.1f} tok/s ({t['predicted_n']} tokens)")
    return lines


def read_run(run_dir):
    records = [json.loads(line) for line in (run_dir / "trace.jsonl").read_text().splitlines() if line.strip()]
    times = {r["step"]: r["duration_s"] for r in records if r["step"] in STEPS and r["status"] == "ok"}
    info = json.loads((run_dir / "info.json").read_text()) if (run_dir / "info.json").exists() else {}
    return info, times, records


def main(measure=False):
    out = ["Latency report", "==============", "", "Hardware:"]
    out += ["  " + line for line in hardware()]
    out += ["", "Backend: llama.cpp llama-server, Qwen3-4B-Instruct-2507 Q4_K_M GGUF, ctx 8192, -t 6"]
    out += ["  " + line for line in backend(measure)]

    runs = sorted(p for p in RUNS.glob("run_*") if (p / "trace.jsonl").exists())
    header = f"{'step':<12}" + "".join(f"{p.name:>10}" for p in runs) + f"{'avg*':>10}"
    out += ["", "Per-step time in seconds (* avg over complete runs only):", header, "-" * len(header)]
    data = [read_run(p) for p in runs]
    complete = [t for _, t, _ in data if all(s in t for s in STEPS)]
    for step in STEPS:
        cells = "".join(f"{t[step]:>10.1f}" if step in t else f"{'-':>10}" for _, t, _ in data)
        avg = sum(t[step] for t in complete) / len(complete) if complete else 0
        out.append(f"{step:<12}{cells}{avg:>10.1f}")
    totals = [sum(t.values()) for _, t, _ in data]
    avg_total = sum(sum(t.values()) for t in complete) / len(complete) if complete else 0
    out.append("-" * len(header))
    out.append(f"{'TOTAL':<12}" + "".join(f"{x:>10.1f}" for x in totals) + f"{avg_total:>10.1f}")
    out.append(f"{'TOTAL (min)':<12}" + "".join(f"{x / 60:>10.1f}" for x in totals) + f"{avg_total / 60:>10.1f}")

    out += ["", "Runs:"]
    for p, (info, times, records) in zip(runs, data):
        llm = sum(v for k, v in times.items() if k not in ("load", "render"))
        status = "complete" if all(s in times for s in STEPS) else f"partial ({len(times)}/{len(STEPS)} steps)"
        events = [r["step"] for r in records if r["step"].startswith("bot_")]
        out.append(f"  {p.name}: started {info.get('started_at', '?')}, chat {info.get('chat_id', '?')}, "
                   f"{info.get('duration_min', '?')} min lesson, {info.get('language', '?')}; {status}; "
                   f"LLM + web steps {llm:.0f} s ({100 * llm / max(sum(times.values()), 1):.1f}% of total; load+render {sum(times.values()) - llm:.1f} s)"
                   + (f"; bot events: {', '.join(events)}" if events else ""))
    print("\n".join(out))


if __name__ == "__main__":
    main(measure="--measure" in sys.argv)
