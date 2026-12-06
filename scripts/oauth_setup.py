"""One-time interactive helper to generate OAuth 2.0 user token JSON for Google Search Console.

Supports both:
1. Client ID / Secret / Redirect URI directly from .env or .env.local
   (GOOGLE_GSC_CLIENT_ID, GOOGLE_GSC_CLIENT_SECRET, GOOGLE_GSC_REDIRECT_URI)
2. Downloaded client_secret.json via --client-secrets

Supports both --manual (paste redirected URL from browser; works with https://localhost:3000/...)
and --local-server (automatic callback on http://localhost:<port>/).
"""

from __future__ import annotations

import argparse
import contextlib
import os
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv

from services.search_console import GSC_READONLY_SCOPES
from utils.env_manager import resolve_active_env_path, upsert_env_values

ROOT_DIR = Path(__file__).resolve().parent.parent


def build_client_config_from_env(
    *,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
) -> dict[str, Any]:
    """Build google_auth_oauthlib client_config dict from env credentials."""
    cid = client_id.strip()
    csec = client_secret.strip()
    ruri = redirect_uri.strip() or "http://localhost:8080/"
    if not cid or not csec:
        raise ValueError("GOOGLE_GSC_CLIENT_ID and GOOGLE_GSC_CLIENT_SECRET are required.")
    return {
        "web": {
            "client_id": cid,
            "client_secret": csec,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [ruri],
        }
    }


def extract_auth_code(callback_input: str) -> str:
    """Extract OAuth authorization `code` from either a full redirected URL or a raw code."""
    raw = callback_input.strip()
    if not raw:
        raise ValueError("Empty callback URL or authorization code.")
    if raw.startswith(("http://", "https://")):
        parsed = urlparse(raw)
        params = parse_qs(parsed.query)
        if "error" in params:
            raise ValueError(f"Google OAuth returned error: {params['error'][0]}")
        codes = params.get("code")
        if not codes or not codes[0]:
            raise ValueError("No `code=` query parameter found in the pasted URL.")
        return codes[0]
    return raw


def _load_dotenv_files() -> None:
    for name in (".env", ".env.local"):
        p = ROOT_DIR / name
        if p.is_file():
            load_dotenv(p, override=False)


def main() -> None:
    _load_dotenv_files()

    parser = argparse.ArgumentParser(
        description="Authorize Google Search Console (read-only) via OAuth 2.0."
    )
    parser.add_argument(
        "--client-secrets",
        default="",
        help="Optional path to Google OAuth client_secret JSON file (if omitted, reads .env/.env.local)",
    )
    parser.add_argument(
        "--output",
        default="./credentials/gsc_oauth_token.json",
        help="Output path for the authorized user token JSON",
    )
    parser.add_argument(
        "--manual",
        action="store_true",
        help="Use copy-paste callback URL mode (auto-enabled for https:// redirect URIs)",
    )
    parser.add_argument(
        "--local-server",
        action="store_true",
        help="Run local HTTP callback server instead of manual copy-paste",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="Port for --local-server mode (default: 8080)",
    )
    args = parser.parse_args()

    from google_auth_oauthlib.flow import Flow, InstalledAppFlow

    redirect_uri = os.getenv("GOOGLE_GSC_REDIRECT_URI", "http://localhost:8080/").strip()
    use_manual = args.manual or (not args.local_server and redirect_uri.startswith("https://"))

    if args.client_secrets:
        secrets_path = Path(args.client_secrets)
        if not secrets_path.is_file():
            raise SystemExit(f"Client secrets file not found: {secrets_path}")
        if use_manual:
            flow = Flow.from_client_secrets_file(
                str(secrets_path), scopes=GSC_READONLY_SCOPES, redirect_uri=redirect_uri
            )
            creds = _run_manual_flow(flow)
        else:
            installed_flow = InstalledAppFlow.from_client_secrets_file(
                str(secrets_path), GSC_READONLY_SCOPES
            )
            creds = installed_flow.run_local_server(
                port=args.port, access_type="offline", prompt="consent"
            )
    else:
        client_id = os.getenv("GOOGLE_GSC_CLIENT_ID", "")
        client_secret = os.getenv("GOOGLE_GSC_CLIENT_SECRET", "")
        try:
            client_config = build_client_config_from_env(
                client_id=client_id,
                client_secret=client_secret,
                redirect_uri=redirect_uri,
            )
        except ValueError as exc:
            raise SystemExit(
                f"{exc}\nใส่ GOOGLE_GSC_CLIENT_ID และ GOOGLE_GSC_CLIENT_SECRET ใน .env.local "
                "หรือส่ง --client-secrets <file.json>"
            ) from exc

        if use_manual:
            flow = Flow.from_client_config(
                client_config, scopes=GSC_READONLY_SCOPES, redirect_uri=redirect_uri
            )
            creds = _run_manual_flow(flow)
        else:
            installed_flow = InstalledAppFlow.from_client_config(
                client_config, GSC_READONLY_SCOPES
            )
            creds = installed_flow.run_local_server(
                port=args.port, access_type="offline", prompt="consent"
            )

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(creds.to_json(), encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(out_path, 0o600)

    env_path = upsert_env_values(
        {
            "GSC_AUTH_TYPE": "oauth",
            "GSC_OAUTH_TOKEN_PATH": str(out_path),
        },
        env_path=resolve_active_env_path(ROOT_DIR),
    )
    print(f"\n[OK] Saved OAuth token to: {out_path}")
    print(f"[OK] Updated {env_path.name} with GSC_AUTH_TYPE=oauth and GSC_OAUTH_TOKEN_PATH={out_path}")
    print("Restart the bot (`python3 main.py`) and run `/setup wizard` -> ทดสอบการเชื่อมต่อ.")


def _run_manual_flow(flow: Any) -> Any:
    auth_url, _state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    print("\n1. เปิดลิงก์นี้ในเบราว์เซอร์เพื่อ Login Google Search Console:")
    print(f"\n{auth_url}\n")
    with contextlib.suppress(Exception):
        webbrowser.open(auth_url)

    print("2. หลังกดอนุญาต เบราว์เซอร์จะ redirect ไปที่ Redirect URI (หากขึ้น 'ไม่สามารถเข้าถึงเว็บไซต์นี้ได้' เป็นเรื่องปกติ)")
    print("3. คัดลอก URL เต็มจากแถบ Address Bar (ที่มี ?code=...) แล้ววางด้านล่าง:\n")
    pasted = input("Redirected URL (หรือ code): ").strip()
    code = extract_auth_code(pasted)
    flow.fetch_token(code=code)
    return flow.credentials


if __name__ == "__main__":
    main()
