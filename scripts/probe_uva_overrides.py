"""Probe which fields UvA's /api/v1/chat overrides actually honors.

Sends a series of minimal chat requests with different `overrides` payloads
and prints a markdown report of statuses and outputs. Used once to drive
implementation decisions in `uva_server.py`.

Usage:
    uv run python scripts/probe_uva_overrides.py            # markdown to stdout
    uv run python scripts/probe_uva_overrides.py --json     # raw JSON of all probes

Reads token from $SESSION_TOKEN or .session_token at the repo root.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import string
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("UVA_BASE_URL", "https://aichat.uva.nl")
TOKEN_FILE = REPO_ROOT / ".session_token"
MODEL = os.environ.get("PROBE_MODEL", "gpt-4o")


def _load_token() -> str:
    env_token = os.environ.get("SESSION_TOKEN", "").strip()
    if env_token:
        return env_token
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text().strip()
        if token:
            return token
    sys.exit(
        "No session token found.\n"
        "Set $SESSION_TOKEN or run: uv run python extract.py --output .session_token"
    )


def _random_id(n: int = 16) -> str:
    return "".join(random.choices(string.ascii_letters + string.digits, k=n))


def _send(token: str, prompt: str, overrides: dict) -> tuple[int, str]:
    overrides = {"model": MODEL, **overrides}
    payload = {
        "id": _random_id(38),
        "message": {
            "parts": [{"type": "text", "text": prompt}],
            "id": _random_id(16),
            "role": "user",
        },
        "flags": {
            "studyMode": False,
            "enforceInternetSearch": False,
            "enforceArtifactCreation": False,
            "enforceImageGeneration": False,
            "regenerate": False,
            "continue": False,
            "isNewChat": True,
        },
        "overrides": overrides,
        "requestTime": datetime.now(timezone.utc).isoformat(),
    }
    resp = requests.post(
        f"{BASE_URL}/api/v1/chat",
        headers={
            "Cookie": f"__Secure-next-auth.session-token={token}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=180,
    )
    return resp.status_code, resp.text


def _extract_text(sse_body: str) -> str:
    out: list[str] = []
    for line in sse_body.split("\n"):
        if not line.startswith("data: "):
            continue
        try:
            data = json.loads(line[6:])
        except Exception:
            continue
        if data.get("type") == "text-delta":
            out.append(data.get("delta", ""))
    return "".join(out)


PROMPT_RANDOM = "Pick a random integer between 1 and 100. Output only the digits, nothing else."
PROMPT_LONG = "Write 800 words of fiction about a robot exploring Mars. Begin immediately."
PROMPT_STOP = "Count slowly: one, two, three, BANANA, four, five, six. Output every word on its own line."
PROMPT_JSON = 'Reply with exactly this JSON object and nothing else: {"answer": 42}'

PROBES: list[dict] = [
    {"name": "baseline (no overrides)", "prompt": PROMPT_RANDOM, "overrides": {}, "runs": 2},
    {"name": "temperature=0.0 (snake)", "prompt": PROMPT_RANDOM, "overrides": {"temperature": 0.0}, "runs": 2},
    {"name": "temperature=1.8 (snake)", "prompt": PROMPT_RANDOM, "overrides": {"temperature": 1.8}, "runs": 2},
    {"name": "maxTokens=15 (camel)", "prompt": PROMPT_LONG, "overrides": {"maxTokens": 15}, "runs": 1},
    {"name": "max_tokens=15 (snake)", "prompt": PROMPT_LONG, "overrides": {"max_tokens": 15}, "runs": 1},
    {"name": "topP=0.1", "prompt": PROMPT_RANDOM, "overrides": {"topP": 0.1, "temperature": 1.0}, "runs": 2},
    {"name": "seed=42 (twice)", "prompt": PROMPT_RANDOM, "overrides": {"seed": 42, "temperature": 1.0}, "runs": 2},
    {"name": "stop=['BANANA']", "prompt": PROMPT_STOP, "overrides": {"stop": ["BANANA"]}, "runs": 1},
    {"name": "responseFormat=json_object", "prompt": PROMPT_JSON, "overrides": {"responseFormat": {"type": "json_object"}}, "runs": 1},
    {"name": "unknownField=garbage", "prompt": "Say hi briefly.", "overrides": {"unknownField": "garbage", "anotherFake": 123}, "runs": 1},
]


def _truncate(s: str, n: int = 240) -> str:
    s = s.replace("\n", "\\n")
    return s if len(s) <= n else s[:n] + "…"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="emit raw JSON instead of markdown")
    args = ap.parse_args()

    token = _load_token()
    results: list[dict] = []

    for probe in PROBES:
        runs = []
        for _ in range(probe["runs"]):
            try:
                status, body = _send(token, probe["prompt"], dict(probe["overrides"]))
                text = _extract_text(body) if status < 400 else ""
                runs.append({
                    "status": status,
                    "output": text,
                    "raw_preview": body[:300] if status >= 400 or not text else None,
                })
            except Exception as exc:
                runs.append({"status": -1, "error": str(exc)})
        results.append({"probe": probe["name"], "overrides": probe["overrides"], "prompt": probe["prompt"], "runs": runs})

    if args.json:
        print(json.dumps(results, indent=2))
        return

    print(f"# UvA `/api/v1/chat` overrides probe\n")
    print(f"Model: `{MODEL}` · base: `{BASE_URL}` · {datetime.now(timezone.utc).isoformat()}\n")
    for r in results:
        print(f"## {r['probe']}")
        print(f"```json\n{json.dumps(r['overrides'], indent=2)}\n```")
        print(f"Prompt: `{_truncate(r['prompt'], 120)}`\n")
        for i, run in enumerate(r["runs"], 1):
            if "error" in run:
                print(f"- run {i}: **error** — {run['error']}")
                continue
            status = run["status"]
            if status >= 400:
                print(f"- run {i}: **HTTP {status}** — `{_truncate(run.get('raw_preview') or '', 200)}`")
            else:
                out = run["output"]
                print(f"- run {i}: HTTP {status}, len={len(out)} → `{_truncate(out)}`")
        print()


if __name__ == "__main__":
    main()
