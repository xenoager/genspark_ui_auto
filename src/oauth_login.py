"""1회 실행용 OAuth 로그인 스크립트.

개인 Google Drive 업로드를 위해 OAuth 토큰을 생성/저장합니다.

1) GCP 콘솔에서 OAuth 클라이언트(Desktop App) 생성
2) 다운로드한 client_secret...json을 config의 google.oauth_client_json 경로로 저장
3) python -m src.oauth_login

완료되면 config의 google.oauth_token_json 경로에 토큰이 저장되고,
이후 python -m src.main 실행 시 OAuth로 Drive/Sheets 접근합니다.
"""

from __future__ import annotations

import os

from google_auth_oauthlib.flow import InstalledAppFlow

from .config import load_config
from .google_clients import SCOPES


def main() -> None:
    cfg = load_config()

    client_json = cfg.google.oauth_client_json
    token_json = cfg.google.oauth_token_json

    if not os.path.exists(client_json):
        raise FileNotFoundError(
            f"OAuth client json not found: {client_json}. "
            "GCP 콘솔에서 OAuth 클라이언트를 만들고 해당 파일을 저장하세요."
        )

    os.makedirs(os.path.dirname(token_json) or ".", exist_ok=True)

    flow = InstalledAppFlow.from_client_secrets_file(client_json, SCOPES)
    creds = flow.run_local_server(port=0)

    with open(token_json, "w", encoding="utf-8") as f:
        f.write(creds.to_json())

    print(f"✅ OAuth token saved: {token_json}")


if __name__ == "__main__":
    main()
