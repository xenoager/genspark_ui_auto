from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from pathlib import Path
import os

import yaml


# -----------------------------
# Dataclasses (config schema)
# -----------------------------


@dataclass
class ProjectConfig:
    log_level: str
    artifacts_dir: str
    downloads_dir: str


@dataclass
class GoogleConfig:
    service_account_json: str
    sheet_id: str
    worksheet_name: str
    drive_parent_folder_id: str

    # 인증 방식
    # - service_account: 서비스 계정(JSON)
    # - oauth: 내 구글 계정(OAuth, 개인 드라이브 업로드 가능 / 권장)
    auth_mode: str = "service_account"

    # oauth 모드에서 사용(Desktop App OAuth 클라이언트)
    oauth_client_json: str = "secrets/oauth_client.json"
    oauth_token_json: str = "secrets/oauth_token.json"
    # token.json 이 없을 때 main 실행 중 자동으로 OAuth 로그인 플로우를 열지 여부
    # (권장: False, 먼저 `python -m src.oauth_login`로 토큰 생성)
    oauth_auto_authorize: bool = False


@dataclass
class SheetColumnsConfig:
    id: str
    prompt_prefix: str
    image_prefix: str
    prompt_count: int


@dataclass
class RetriesConfig:
    attempts: int
    delay_seconds: int


@dataclass
class ProcessingConfig:
    # NOTE: non-default fields must come first (Python dataclasses rule).
    start_row: int
    max_rows: int
    retries: RetriesConfig

    # Optional stop logic
    stop_when_prompt1_empty: bool = False
    stop_when_all_prompts_empty: bool = True

    # Optional: start processing from the row where ID == start_id
    start_id: Optional[str] = None
    clean_downloads_on_start: bool = True


@dataclass
class ViewportConfig:
    width: int
    height: int


@dataclass
class TimeoutsConfig:
    ready: int
    download: int
    viewer_open: int


@dataclass
class SelectorsConfig:
    """Genspark UI에서 Playwright가 찾는 주요 셀렉터 모음.

    Python dataclasses 규칙상(기본값 있는 필드 뒤에 기본값 없는 필드 금지)
    일부 필드에 기본값을 부여해두었습니다.
    config.yaml에서 원하는 값으로 언제든 덮어쓸 수 있습니다.
    """

    # 9:16 비율 선택 UI (모델/설정 바에 있는 비율 선택 버튼 및 옵션)
    # UI가 업데이트되며 태그/구조가 살짝 바뀌는 경우가 있어 OR 셀렉터로 넉넉히 잡습니다.
    aspect_ratio_button: str = 'div.model-button.aspect-ratio-selector, .aspect-ratio-selector'
    ratio_option: str = 'div.ratio-option'
    ratio_label: str = 'div.ratio-label'

    # 프롬프트 입력/전송
    # UI가 종종 업데이트되어 textarea의 name 속성이 바뀌거나(wrapper 구조 변경),
    # 로딩 타이밍에 따라 순간적으로 미탐지되는 경우가 있어 OR 셀렉터로 넉넉히 잡습니다.
    prompt_input: str = (
        "textarea[name='query'], "
        "div.prompt-input-wrapper textarea, "
        "textarea[placeholder*='상상하는 장면'], "
        "textarea[placeholder*='상상']"
    )
    send_button: str = 'div.enter-icon-wrapper'

    # 결과 카드/썸네일
    result_items: str = 'div.generated-images div.main-image-item'
    result_item_image: str = "img[src*='/api/files/']"

    # 다운로드
    direct_download_button: str = 'button.download-button'
    viewer_download_button: str = 'button.download-button'
    viewer_main_image: str = "div[role='dialog'] img, img[src*='genspark.ai/api/files']"


@dataclass
class GensparkConfig:
    url: str
    profile_dir: str

    # 기본 비율(자동화 시작 시 이 값으로 선택 시도)
    aspect_ratio: str = '9:16'

    headless: bool = False
    login_grace_seconds: int = 20  # 브라우저 오픈 후 수동 로그인/2FA 대응 유예(초). 0이면 대기 없음.
    # Python 3.13 dataclasses: dataclass 인스턴스를 기본값으로 두면
    # "mutable default"로 간주되어 ValueError가 납니다.
    viewport: ViewportConfig = field(default_factory=lambda: ViewportConfig(width=1500, height=900))
    timeouts_ms: TimeoutsConfig = field(
        default_factory=lambda: TimeoutsConfig(ready=240000, download=240000, viewer_open=30000)
    )

    # On Windows, using system Chrome can be more stable:
    #   - browser_channel: "chromium" (Playwright bundled) or "chrome" (system)
    browser_channel: str = "chromium"
    executable_path: Optional[str] = None

    selectors: SelectorsConfig = field(
        default_factory=lambda: SelectorsConfig(
            prompt_input=(
                "textarea[name='query'], "
                "div.prompt-input-wrapper textarea, "
                "textarea[placeholder*='상상하는 장면'], "
                "textarea[placeholder*='Describe']"
            ),
            send_button="div.enter-icon-wrapper",
            result_items="div.generated-images div.main-image-item",
            result_item_image="img",
            direct_download_button="button.download-button[title='다운로드'], button.download-button[aria-label='다운로드']",
            viewer_download_button="button[title='다운로드'], button[aria-label='다운로드'], button[title='Download'], button[aria-label='Download']",
            viewer_main_image="div[role='dialog'] img, img[src*='genspark.ai/api/files']",
        )
    )


@dataclass
class AppConfig:
    project: ProjectConfig
    google: GoogleConfig
    sheet_columns: SheetColumnsConfig
    processing: ProcessingConfig
    genspark: GensparkConfig


# -----------------------------
# Loader
# -----------------------------


def _get(d: dict, key: str, default: Any = None) -> Any:
    return d[key] if key in d else default


def load_config(path: str | None = None) -> AppConfig:
    """Load config.yaml. If 'path' is None, uses env GENSPARK_CONFIG or 'config.yaml'."""
    if path is None or str(path).strip() == "":
        path = os.environ.get("GENSPARK_CONFIG", "config.yaml")

    p = Path(path)
    if not p.is_absolute():
        # project root = .../src/..
        root_dir = Path(__file__).resolve().parents[1]
        p = root_dir / p

    with open(p, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    project_raw = raw.get("project", {})
    google_raw = raw.get("google", {})
    sheet_cols_raw = raw.get("sheet_columns", {})
    processing_raw = raw.get("processing", {})
    genspark_raw = raw.get("genspark", {})

    project = ProjectConfig(
        log_level=str(_get(project_raw, "log_level", "INFO")),
        artifacts_dir=str(_get(project_raw, "artifacts_dir", "artifacts")),
        downloads_dir=str(_get(project_raw, "downloads_dir", "downloads")),
    )

    google = GoogleConfig(
        # --- Spreadsheet / Drive common ---
        sheet_id=str(_get(google_raw, "sheet_id")),
        worksheet_name=str(_get(google_raw, "worksheet_name")),
        drive_parent_folder_id=str(_get(google_raw, "drive_parent_folder_id")),

        # --- Auth mode ---
        # service_account: secrets/service_account.json 사용
        # oauth: secrets/oauth_client.json + secrets/oauth_token.json 사용
        auth_mode=str(_get(google_raw, "auth_mode", "service_account")),

        # --- Service account ---
        service_account_json=str(_get(google_raw, "service_account_json", "secrets/service_account.json")),

        # --- OAuth ---
        oauth_client_json=str(_get(google_raw, "oauth_client_json", "secrets/oauth_client.json")),
        oauth_token_json=str(_get(google_raw, "oauth_token_json", "secrets/oauth_token.json")),
        oauth_auto_authorize=bool(_get(google_raw, "oauth_auto_authorize", False)),
    )

    sheet_columns = SheetColumnsConfig(
        id=str(_get(sheet_cols_raw, "id", "ID")),
        prompt_prefix=str(_get(sheet_cols_raw, "prompt_prefix", "Image_Prompt")),
        image_prefix=str(_get(sheet_cols_raw, "image_prefix", "Image")),
        prompt_count=int(_get(sheet_cols_raw, "prompt_count", 5)),
    )

    retries_raw = _get(processing_raw, "retries", {})
    retries = RetriesConfig(
        attempts=int(_get(retries_raw, "attempts", 2)),
        delay_seconds=int(_get(retries_raw, "delay_seconds", 3)),
    )

    processing = ProcessingConfig(
        start_row=int(_get(processing_raw, "start_row", 2)),
        max_rows=int(_get(processing_raw, "max_rows", 0)),
        retries=retries,
        stop_when_prompt1_empty=bool(_get(processing_raw, "stop_when_prompt1_empty", False)),
        stop_when_all_prompts_empty=bool(_get(processing_raw, "stop_when_all_prompts_empty", True)),
        start_id=_get(processing_raw, "start_id", None),
        clean_downloads_on_start=bool(_get(processing_raw, "clean_downloads_on_start", True)),
    )

    viewport_raw = _get(genspark_raw, "viewport", {})
    viewport = ViewportConfig(
        width=int(_get(viewport_raw, "width", 1500)),
        height=int(_get(viewport_raw, "height", 900)),
    )

    timeouts_raw = _get(genspark_raw, "timeouts_ms", {})
    timeouts_ms = TimeoutsConfig(
        ready=int(_get(timeouts_raw, "ready", 240000)),
        download=int(_get(timeouts_raw, "download", 240000)),
        viewer_open=int(_get(timeouts_raw, "viewer_open", 30000)),
    )

    selectors_raw = _get(genspark_raw, "selectors", {})
    selectors = SelectorsConfig(
        aspect_ratio_button=str(_get(selectors_raw, 'aspect_ratio_button', 'div.model-button.aspect-ratio-selector')) ,
        ratio_option=str(_get(selectors_raw, 'ratio_option', 'div.ratio-option')) ,
        prompt_input=str(_get(selectors_raw, "prompt_input", "textarea[name='query']")),
        send_button=str(_get(selectors_raw, "send_button", "div.enter-icon-wrapper")),
        result_items=str(_get(selectors_raw, "result_items", "div.generated-images div.main-image-item")),
        result_item_image=str(_get(selectors_raw, "result_item_image", "img")),
        direct_download_button=str(
            _get(
                selectors_raw,
                "direct_download_button",
                "button.download-button[title='다운로드'], button.download-button[aria-label='다운로드']",
            )
        ),
        viewer_download_button=str(
            _get(
                selectors_raw,
                "viewer_download_button",
                "button[title='다운로드'], button[aria-label='다운로드'], button[title='Download'], button[aria-label='Download']",
            )
        ),
        viewer_main_image=str(
            _get(
                selectors_raw,
                "viewer_main_image",
                "div[role='dialog'] img, img[src*='genspark.ai/api/files']",
            )
        ),
    )

    genspark = GensparkConfig(
        url=str(_get(genspark_raw, "url")),
        aspect_ratio=str(_get(genspark_raw, 'aspect_ratio', '9:16')) ,
        profile_dir=str(_get(genspark_raw, "profile_dir")),
        headless=bool(_get(genspark_raw, "headless", False)),
        login_grace_seconds=int(_get(genspark_raw, "login_grace_seconds", 20)),
        viewport=viewport,
        timeouts_ms=timeouts_ms,
        browser_channel=str(_get(genspark_raw, "browser_channel", "chromium")),
        executable_path=_get(genspark_raw, "executable_path", None),
        selectors=selectors,
    )

    return AppConfig(
        project=project,
        google=google,
        sheet_columns=sheet_columns,
        processing=processing,
        genspark=genspark,
    )
