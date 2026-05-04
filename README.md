# UvA AI Proxy

An OpenAI-compatible API proxy for [aichat.uva.nl](https://aichat.uva.nl) — the University of Amsterdam's AI chat platform. It lets you connect any tool that speaks the OpenAI API (OpenWebUI, LibreChat, OpenClaude, CLI, Cursor, etc.) to UvA's AI models using your existing UvA session.

## Features

- **OpenAI-compatible endpoints** — `GET /v1/models` and `POST /v1/chat/completions`
- **Streaming & non-streaming** responses
- **Persistent conversation threads** — follow-up messages continue in the same UvA chat instead of opening a new one
- **Model alias resolution** — short names like `sonnet`, `haiku`, `gpt`, `mistral`, `oss`, etc. are mapped to full UvA model IDs automatically
- **Actual model reporting** — the response reflects the model UvA actually ran, not just what was requested
- **File uploads** — attach files with `@file.pdf` in OpenClaude; they are automatically uploaded to UvA and included in the conversation context
- **Artifact saving** — when UvA generates a code file or document, it is automatically saved to your working directory
- **Title-request interception** — OpenClaude's background title-generation requests are answered locally so they don't create extra UvA chats
- **Multiple models** — All models that are available on the UvA AI Chat (as of now: GPT-5.1, Claude Haiku 4.5, Claude Sonnet 4.6, GPT-4.1, GPT-4o, GPT-5, GPT-5-mini, GPT-5-nano, GPT-OSS-120b, Mistral Large)
- **CORS enabled** — browser-based tools can connect directly

## Requirements

- [`uv`](https://docs.astral.sh/uv/) (it will provision Python 3.12 automatically)
- An UvA account (see [Getting a Session Token](#getting-a-session-token))

## Installation

```bash
git clone https://github.com/immischein/UvA-AI-proxy.git
cd UvA-AI-proxy/

uv sync                          # creates .venv, installs all dependencies
uv run playwright install chromium
```
## Quickstart
One command — extracts a session token if needed (opens a browser the first time), then starts the server.
```bash
uv run main.py
```

## Getting a Session Token

Use the included `extract.py` script to obtain your `__Secure-next-auth.session-token` from the UvA AI chat site.

```bash
# Opens a visible browser — log in manually, token is printed automatically
uv run python extract.py

# Headless mode (only works if SSO auto-login succeeds)
uv run python extract.py --headless

# Save the token to a file
uv run python extract.py --output .session_token
```

## Running the Server

```bash
SESSION_TOKEN=<your-token> uv run python uva_server.py
```

Or if you saved the token to `.session_token`:

```bash
SESSION_TOKEN=$(cat .session_token) uv run python uva_server.py
```

The server starts on `http://0.0.0.0:8000` by default.

### Environment Variables

| Variable | Default | Description |
|---|---|---|
| `SESSION_TOKEN` | *(required)* | Your UvA NextAuth session token |
| `HOST` | `0.0.0.0` | Host to bind to |
| `PORT` | `8000` | Port to listen on |
| `UVA_BASE_URL` | `https://aichat.uva.nl` | UvA API base URL |
| `KNOWN_MODELS` | *(see below)* | Comma-separated list of models to expose |
| `UPLOAD_DIR` | `uploads/` | Directory for locally stored uploaded files |

**Default models:** `gpt-5.1, claude-haiku-4.5, claude-sonnet-4.6, gpt-4.1, gpt-4o, gpt-5, gpt-5-mini, gpt-5-nano, gpt-oss-120b, mistral-large`

## Connecting a Client

Point your OpenAI-compatible client to:

```
Base URL:  http://<host>:8000/v1
API Key:   any non-empty string (e.g. "uva")
```

### Example: curl

```bash
curl http://localhost:8000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-4o",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'
```

### Example: Claude Code CLI (via openclaude)

Set the base URL to `http://localhost:8000` in your openclaude config. Then use it normally — file attachments with `@file.pdf` are uploaded automatically, and any code/document artifacts the model generates are saved directly to your working directory.

## File Uploads

### From OpenClaude CLI

Just reference a file with `@`:

```
@"/path/to/document.pdf"  summarise this
```

The proxy detects the path, uploads the file to UvA's document API, and includes it in the conversation context automatically.

### Via the upload endpoint

```bash
# Upload a file
curl -X POST http://localhost:8000/upload -F "file=@report.pdf"

# List uploaded files
curl http://localhost:8000/files

# Download a file
curl http://localhost:8000/download/report.pdf -o report.pdf
```

Or use the included `file_client.py`:

```bash
python file_client.py upload report.pdf
python file_client.py list
python file_client.py download report.pdf
```

## Artifact Saving

When the model generates a file (e.g. you ask it to *"write a helloworld.py"*), the proxy intercepts the `create_artifact` event and saves the file directly to your current working directory. No manual copy-paste needed.

## OpenAI parameter compatibility

The proxy accepts the full OpenAI Chat Completions request shape, but UvA's
upstream `/api/v1/chat` only forwards a small subset of fields to the model.
This is what we observed empirically (see `scripts/probe_uva_overrides.py`):

| Field | Status | Notes |
|---|---|---|
| `model` | ✅ honored | mapped to UvA's model id |
| `messages` | ✅ honored | system + history are folded into a single system prompt |
| `stream` | ✅ honored | SSE replay of UvA's stream |
| `stream_options.include_usage` | ✅ honored | proxy-side; emits a final usage chunk before `[DONE]` |
| `max_tokens` | ✅ honored | forwarded to UvA as `maxTokens`. Azure-backed models (GPT-*) reject values <16 |
| `temperature` | ⚠️ accepted, appears ignored | UvA returns the same template across `temp=0.0` and `temp=1.8`; not bulletproof |
| `top_p` | ⚠️ accepted, appears ignored | same caveat |
| `seed` | ⚠️ accepted, appears ignored | OpenAI seed is best-effort upstream; we couldn't confirm forwarding either way |
| `stop` / `stop_sequences` | ❌ accepted, dropped | tested stop strings appeared in output |
| `presence_penalty`, `frequency_penalty` | ⚠️ accepted, no observable effect | |
| `response_format` (json mode / json_schema) | ❌ accepted, dropped | model returns markdown-fenced JSON |
| `tools`, `tool_choice`, `function_call` | ❌ accepted, dropped | UvA has no native tool-call support |
| `logprobs`, `top_logprobs`, `n`, `user`, `metadata` | ❌ accepted, dropped | |

In short: only `model`, `max_tokens`, `messages`, and `stream*` are reliable.
Other params don't error — clients can keep sending them — but they have no
effect. To re-verify on your own UvA tenant, run:

```bash
uv run python scripts/probe_uva_overrides.py
```

## Notes

- Conversation thread state is kept in memory — restarting the server starts fresh threads.
- Multi-turn history is injected into the system prompt since UvA's API only accepts single user turns.

## Money Counter
To see how much money you saved using UvA AI,compared to online available prices.

The Money Counter data is also accessible as JSON at `http://localhost:8000/savings`
Alternatively you can add the following lines to the openclaude cli statusline.sh. : 
```#!/usr/bin/env bash                                                                                                                                
                                                                   
  uva_result=$(curl -sf --max-time 1 http://localhost:8000/savings 2>/dev/null)
  saved=$(echo "$uva_result" | jq -r '.total_saved_eur // empty' 2>/dev/null)                                                                        
  if [ -n "$saved" ]; then                                                                                                                           
      echo "You saved €$(printf '%.2f' "$saved") using UvA AI"                                                                                       
  fi                                                                                                                                                 
```

More information on how to add parameters to your statusline can be found in the official documentation of Anthropic, under "Manually configure a status line".

. 
`https://code.claude.com/docs/en/statusline`

Please note that the savings are an estimate and should thus be taken with a grain of salt.

## License

GPLv3
