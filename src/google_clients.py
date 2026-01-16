"""Google API clients (Sheets via gspread + Drive v3).

기존 v9는 서비스계정만 지원했는데,
개인 Google Drive 업로드는 서비스계정이 'storage quota 없음'으로 막히는 케이스가 많습니다.
그래서 OAuth(내 구글 계정) 모드를 추가했습니다.
"""

from __future__ import annotations

import os
import logging
from typing import Tuple

import gspread
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials as UserCredentials
from google.oauth2.service_account import Credentials as ServiceAccountCredentials
from googleapiclient.discovery import build

from .config import GoogleConfig


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _load_service_account(cfg: GoogleConfig):
    if not os.path.exists(cfg.service_account_json):
        raise FileNotFoundError(f"service_account_json 파일이 없습니다: {cfg.service_account_json}")
    return ServiceAccountCredentials.from_service_account_file(cfg.service_account_json, scopes=SCOPES)


def _load_oauth(cfg: GoogleConfig) -> UserCredentials:
    token_path = cfg.oauth_token_json
    if not os.path.exists(token_path):
        raise RuntimeError(
            "OAuth 토큰이 없습니다. 먼저 아래를 1회 실행해서 토큰을 생성하세요.\n"
            "  python -m src.oauth_login\n"
            f"(토큰 경로: {token_path})"
        )

    creds = UserCredentials.from_authorized_user_file(token_path, SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            # 갱신된 토큰 저장
            with open(token_path, "w", encoding="utf-8") as f:
                f.write(creds.to_json())
        else:
            raise RuntimeError(
                "OAuth 토큰이 유효하지 않습니다. 아래를 다시 실행해서 토큰을 재발급하세요.\n"
                "  python -m src.oauth_login"
            )

    return creds


def get_google_clients(cfg: GoogleConfig):
    """Returns (gspread_client, drive_service)."""
    log = logging.getLogger("genspark-auto")
    mode = (cfg.auth_mode or "service_account").strip().lower()
    if mode == "oauth":
        creds = _load_oauth(cfg)
    elif mode == "service_account":
        creds = _load_service_account(cfg)
    else:
        raise ValueError(f"google.auth_mode 값이 올바르지 않습니다: {cfg.auth_mode}")

    gs = gspread.authorize(creds)
    drive = build("drive", "v3", credentials=creds)

    # Debug who the OAuth token/service account actually is.
    # Helps avoid "I granted permission" confusion when the token was generated under a different Google account.
    try:
        about = drive.about().get(fields="user(emailAddress),storageQuota(limit,usage,usageInDrive)").execute()
        user_email = (about.get("user") or {}).get("emailAddress")
        quota = about.get("storageQuota") or {}
        if user_email:
            log.info(
                "[GOOGLE] effective_user=%s quota_usage=%s quota_limit=%s",
                "test",
                quota.get("usage"),
                quota.get("limit"),
            )
    except Exception as e:  # pragma: no cover
        log.debug("[GOOGLE] drive.about() failed: %s", e)

    return gs, drive
