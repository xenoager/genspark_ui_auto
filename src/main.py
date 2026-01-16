from __future__ import annotations

import time
import argparse
import sys
import logging
from pathlib import Path

from googleapiclient.errors import HttpError

from .config import load_config
from .logger import setup_logger
from .google_clients import get_google_clients
from .sheets_ops import SheetRepo
from .drive_ops import DriveRepo
from .genspark_playwright import GensparkClient
from .image_ops import ensure_jpg


def run(config_path: str | None = None):
    # Priority: explicit arg > first CLI positional arg > env GENSPARK_CONFIG > default
    cfg_path = config_path or (sys.argv[1] if len(sys.argv) > 1 else None)
    cfg = load_config(cfg_path)
    log = setup_logger(cfg.project.log_level)

    log.info(
        "[GOOGLE] auth_mode=%s oauth_token=%s service_account=%s",
        cfg.google.auth_mode,
        getattr(cfg.google, "oauth_token_json", ""),
        cfg.google.service_account_json,
    )

    artifacts_dir = Path(cfg.project.artifacts_dir)
    downloads_dir = Path(cfg.project.downloads_dir)
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    downloads_dir.mkdir(parents=True, exist_ok=True)

    # 시작 시 downloads 폴더를 비워서 이전 다운로드 파일(.png/.crdownload 등)로 인한
    # 오탐/스킵/파일매칭 문제를 방지합니다.
    if getattr(cfg.processing, 'clean_downloads_on_start', True):
        import shutil
        removed = 0
        for child in downloads_dir.iterdir():
            try:
                if child.is_file() or child.is_symlink():
                    child.unlink(missing_ok=True)
                else:
                    shutil.rmtree(child, ignore_errors=True)
                removed += 1
            except Exception:
                log.exception(f"[CLEAN] failed to remove {child}")
        if removed:
            log.info(f"[CLEAN] downloads 비움: {removed}개 항목 제거")

    gs, drive = get_google_clients(cfg.google)

    sheet = SheetRepo(
        gspread_client=gs,
        sheet_id=cfg.google.sheet_id,
        worksheet_name=cfg.google.worksheet_name,
        columns=cfg.sheet_columns,
    )

    drive_repo = DriveRepo(
        drive_service=drive,
        parent_folder_id=cfg.google.drive_parent_folder_id,
    )

    resolved_start_row = cfg.processing.start_row
    if getattr(cfg.processing, 'start_id', None):
        found_row = sheet.find_row_by_id(cfg.processing.start_id)
        if found_row:
            resolved_start_row = found_row
            logging.info('start_id=%s -> start_row=%s', cfg.processing.start_id, resolved_start_row)
        else:
            logging.warning('start_id=%s not found. Using start_row=%s', cfg.processing.start_id, resolved_start_row)

    genspark = GensparkClient(
        url=cfg.genspark.url,
        profile_dir=cfg.genspark.profile_dir,
        headless=cfg.genspark.headless,
        login_grace_seconds=getattr(cfg.genspark, 'login_grace_seconds', 20),
        browser_channel=getattr(cfg.genspark, 'browser_channel', 'chromium'),
        executable_path=getattr(cfg.genspark, 'executable_path', None),
        viewport=cfg.genspark.viewport,
        selectors=cfg.genspark.selectors,
        timeouts_ms=cfg.genspark.timeouts_ms,
        downloads_dir=downloads_dir,
        artifacts_dir=artifacts_dir,
    )

    genspark.start()
    try:
        tasks = sheet.iter_tasks(
            start_row=resolved_start_row,
            max_rows=cfg.processing.max_rows,
            stop_when_prompt1_empty=cfg.processing.stop_when_prompt1_empty,
            stop_when_all_prompts_empty=cfg.processing.stop_when_all_prompts_empty,
        )

        def _is_storage_quota_exceeded(err: Exception) -> bool:
            if not isinstance(err, HttpError):
                return False
            s = str(err)
            return ("storageQuotaExceeded" in s) or ("Service Accounts do not have storage quota" in s)

        for t in tasks:
            prompt_preview = (t.prompt[:120] + '…') if len(t.prompt) > 120 else t.prompt
            log.info(f"Task: row={t.row_index} id={t.id_value} k={t.k} prompt='{prompt_preview}'")

            # 재실행/재시도 대비: 이미 로컬에 결과(id_k.jpg)가 있으면 Genspark 호출/다운로드를 스킵하고
            # 업로드 + 시트 반영만 수행 (비용/중복 생성 방지)
            final_local = downloads_dir / f"{t.id_value}_{t.k}.jpg"
            if final_local.exists() and final_local.stat().st_size > 0:
                log.info(f"[SKIP] 로컬 파일 존재: {final_local} -> 생성/다운로드 스킵")
            else:
                # 1) 생성/다운로드: 여기만 재시도(네트워크/타임아웃 등)
                downloaded = None
                for gen_attempt in range(1, cfg.processing.retries.attempts + 1):
                    try:
                        downloaded = genspark.generate_and_download_one(prompt=t.prompt, id_value=t.id_value, k=t.k)
                        break
                    except Exception as e:
                        log.exception(
                            f"❌ GENERATE/DOWNLOAD failed attempt={gen_attempt} row={t.row_index} id={t.id_value} k={t.k}: {e}"
                        )
                        if gen_attempt >= cfg.processing.retries.attempts:
                            log.error(f"⛔ Give up GENERATE/DOWNLOAD row={t.row_index} id={t.id_value} k={t.k}")
                            downloaded = None
                            break
                        time.sleep(cfg.processing.retries.delay_seconds)

                if not downloaded:
                    continue

                # 2) 로컬 JPG: id_k.jpg로 저장
                try:
                    if final_local.exists():
                        final_local.unlink()
                    ensure_jpg(downloaded, final_local)
                    log.info(f"[LOCAL] JPG 정리 완료: {final_local}")
                except Exception as e:
                    log.exception(f"❌ LOCAL JPG failed row={t.row_index} id={t.id_value} k={t.k}: {e}")
                    continue

            # 3) Drive 업로드: 업로드만 재시도(프롬프트 재전송 방지)
            folder_id = drive_repo.ensure_id_folder(t.id_value)
            log.info(f"[DRIVE] 업로드 시작: folder_id={folder_id} file={final_local.name}")

            link = None
            for up_attempt in range(1, cfg.processing.retries.attempts + 1):
                try:
                    link = drive_repo.upload_and_share(folder_id=folder_id, local_path=final_local)
                    log.info(f"[DRIVE] 공유 링크: {link}")
                    break
                except Exception as e:
                    if _is_storage_quota_exceeded(e):
                        log.error(
                            "⛔ Google Drive 업로드가 '서비스계정 스토리지 쿼터 없음'으로 차단되었습니다.\n"
                            "   해결: config에서 google.auth_mode: oauth 로 바꾸고\n"
                            "         python -m src.oauth_login 으로 토큰 생성 후 다시 실행하세요."
                        )
                        raise
                    log.exception(
                        f"❌ UPLOAD failed attempt={up_attempt} row={t.row_index} id={t.id_value} k={t.k}: {e}"
                    )
                    if up_attempt >= cfg.processing.retries.attempts:
                        log.error(f"⛔ Give up UPLOAD row={t.row_index} id={t.id_value} k={t.k}")
                        link = None
                        break
                    time.sleep(cfg.processing.retries.delay_seconds)

            if not link:
                continue

            # 4) Sheet 업데이트
            try:
                log.info(f"[SHEET] 업데이트: row={t.row_index} id={t.id_value} Image{t.k}")
                sheet.update_image_link(row_index=t.row_index, k=t.k, link=link)
                log.info("[SHEET] 업데이트 완료")
                log.info(f"✅ DONE row={t.row_index} id={t.id_value} k={t.k}")
            except Exception as e:
                log.exception(f"❌ SHEET update failed row={t.row_index} id={t.id_value} k={t.k}: {e}")
                continue

    finally:
        genspark.stop()

    log.info("All done.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", "-c", default=None, help="Path to config.yaml (default: repo_root/config.yaml)")
    args, _ = ap.parse_known_args()
    run(args.config)