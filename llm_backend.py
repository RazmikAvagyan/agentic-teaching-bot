"""Small client for the local llama.cpp server (OpenAI-compatible API)."""

import json
import os
import re
import time

import httpx
from dotenv import load_dotenv

load_dotenv()

LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:8080/v1").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3-4b-instruct-2507")
TIMEOUT_S = 600  # CPU-only inference is slow


class LLMError(RuntimeError):
    """Raised when the LLM server cannot be reached or returns an error."""


def generate(messages, temperature=0.3, max_tokens=1024):
    """Send chat messages to the LLM and return the answer text."""
    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    try:
        resp = httpx.post(f"{LLM_BASE_URL}/chat/completions", json=payload, timeout=TIMEOUT_S)
        resp.raise_for_status()
    except httpx.ConnectError:
        raise LLMError(
            f"Cannot connect to the LLM server at {LLM_BASE_URL}. "
            "Is llama.cpp's llama-server running?"
        ) from None
    except httpx.TimeoutException:
        raise LLMError(f"LLM server did not answer within {TIMEOUT_S}s.") from None
    except httpx.HTTPStatusError as e:
        raise LLMError(f"LLM server error {e.response.status_code}: {e.response.text[:300]}") from None

    return resp.json()["choices"][0]["message"]["content"].strip()


def _extract_json(text):
    """Parse the first {...} object in text (``` fences allowed)."""
    text = re.sub(r"```(?:json)?", "", text)
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object found")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(obj, dict):
        raise ValueError("JSON is not an object")
    return obj


def generate_json(messages, max_tokens=1200):
    """Like generate(), but returns a parsed JSON object (one retry on bad JSON)."""
    answer = generate(messages, temperature=0.2, max_tokens=max_tokens)
    try:
        return _extract_json(answer)
    except ValueError:
        retry = messages + [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": "Your previous answer was not valid JSON. "
                                        "Reply with only the JSON object."},
        ]
        answer = generate(retry, temperature=0.2, max_tokens=max_tokens)
        try:
            return _extract_json(answer)
        except ValueError as e:
            raise LLMError(f"LLM did not return valid JSON ({e}). Start of answer: {answer[:200]!r}") from None


if __name__ == "__main__":
    start = time.time()
    answer = generate([{"role": "user", "content": "In one sentence, what is a transformer in NLP?"}])
    print(answer)
    print(f"\nTook {time.time() - start:.1f} s")
