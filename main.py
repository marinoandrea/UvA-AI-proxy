"""Entry point: prepare a UvA session token, then run the proxy server.

Run with:
    uv run main.py
"""

import os
import sys
from pathlib import Path

import extract

SCRIPT_DIR = Path(__file__).resolve().parent
TOKEN_FILE = SCRIPT_DIR / ".session_token"


def _resolve_token() -> str:
    if TOKEN_FILE.exists():
        saved = TOKEN_FILE.read_text().strip()
        if saved:
            print("Found existing session token. Validating…")
            if extract.validate_token(saved):
                print("Saved token is valid — using it automatically.")
                return saved
            print("Saved token is invalid or expired. Extracting a new one…")
        else:
            print("Token file is empty. Extracting a new session token…")
    else:
        print("No stored token found. Extracting a new session token…")

    return extract.extract_token(headless=False, output=str(TOKEN_FILE))


def main() -> None:
    print("=== Step 1: handling session token ===")
    try:
        token = _resolve_token().strip()
    except KeyboardInterrupt:
        sys.exit("\nAborted before server start.")
    if not token:
        sys.exit("ERROR: token is empty — aborting.")

    os.environ["SESSION_TOKEN"] = token

    print("=== Step 2: starting UvA proxy server ===")
    # Import after SESSION_TOKEN is set — uva_server validates it at import time.
    import uvicorn

    import uva_server

    try:
        # `lifespan="off"` skips the ASGI startup/shutdown protocol — we don't
        # use it (no @app.on_event handlers) and leaving it on causes a
        # spurious `ERROR: Traceback ... CancelledError` block on Ctrl+C from
        # uvicorn's lifespan task being cancelled mid-await on Python 3.12.
        uvicorn.run(
            uva_server.app,
            host=uva_server.HOST,
            port=uva_server.PORT,
            lifespan="off",
        )
    except KeyboardInterrupt:
        pass
    print("Server stopped.")


if __name__ == "__main__":
    main()
