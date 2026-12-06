"""One-time interactive helper to generate OAuth 2.0 user token JSON for Google Search Console."""

from __future__ import annotations

import argparse
from pathlib import Path

from services.search_console import GSC_READONLY_SCOPES


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Authorize Google Search Console (read-only) via OAuth 2.0."
    )
    parser.add_argument(
        "--client-secrets",
        required=True,
        help="Path to downloaded Google OAuth Desktop client_secret JSON file",
    )
    parser.add_argument(
        "--output",
        default="./credentials/gsc_oauth_token.json",
        help="Output path for the authorized user token JSON",
    )
    args = parser.parse_args()

    from google_auth_oauthlib.flow import InstalledAppFlow

    secrets_path = Path(args.client_secrets)
    if not secrets_path.is_file():
        raise SystemExit(f"Client secrets file not found: {secrets_path}")

    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), GSC_READONLY_SCOPES)
    creds = flow.run_local_server(port=0)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(creds.to_json(), encoding="utf-8")
    print(f"OAuth token saved to {out_path}. Set GSC_AUTH_TYPE=oauth and GSC_OAUTH_TOKEN_PATH={out_path}")


if __name__ == "__main__":
    main()
