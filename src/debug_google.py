"""Google Sheets/Drive permission diagnostics.

This prints the OAuth user email (via Drive 'about'), checks Sheet access,
checks the parent folder metadata/capabilities, and tries a tiny probe upload
followed by delete.

Examples:
  python -m src.debug_google
  python -m src.debug_google --config config.yaml
  python -m src.debug_google --sheet-id <SHEET_ID> --folder-id <FOLDER_ID>
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from googleapiclient.errors import HttpError

from .config import load_config
from .google_clients import get_google_clients
from .logger import setup_logger


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None, help="Path to YAML config")
    ap.add_argument("--sheet-id", default=None, help="Override sheet_id")
    ap.add_argument("--folder-id", default=None, help="Override drive_parent_folder_id")
    args = ap.parse_args()

    cfg = load_config(args.config)
    log = setup_logger(cfg.project.log_level)

    gs, drive = get_google_clients(cfg.google)

    sheet_id = args.sheet_id or cfg.google.sheet_id
    folder_id = args.folder_id or cfg.google.drive_parent_folder_id

    log.info("[DIAG] sheet_id=%s", sheet_id)
    log.info("[DIAG] folder_id=%s", folder_id)

    # Check sheet access
    try:
        sh = gs.open_by_key(sheet_id)
        ws = sh.worksheet(cfg.google.worksheet_name)
        log.info("[DIAG] Sheet OK: title=%s, worksheet=%s", sh.title, ws.title)
    except Exception as e:
        log.error("[DIAG] Sheet FAILED: %s", e)

    # Check folder metadata/capabilities
    try:
        meta = drive.files().get(
            fileId=folder_id,
            supportsAllDrives=True,
            fields="id,name,mimeType,driveId,capabilities(canAddChildren,canEdit)",
        ).execute()
        log.info(
            "[DIAG] Folder meta: name=%s mimeType=%s driveId=%s canAddChildren=%s canEdit=%s",
            meta.get("name"),
            meta.get("mimeType"),
            meta.get("driveId"),
            (meta.get("capabilities") or {}).get("canAddChildren"),
            (meta.get("capabilities") or {}).get("canEdit"),
        )
    except HttpError as e:
        log.error("[DIAG] Folder meta FAILED: %s", e)
        return

    # Probe upload (text) then delete
    try:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "probe.txt"
            p.write_text("probe", encoding="utf-8")

            media = {
                "name": p.name,
                "parents": [folder_id],
                "mimeType": "text/plain",
            }
            created = drive.files().create(
                body=media,
                media_body=str(p),
                fields="id",
                supportsAllDrives=True,
            ).execute()
            fid = created["id"]
            log.info("[DIAG] Probe upload OK: file_id=%s", fid)

            drive.files().delete(fileId=fid, supportsAllDrives=True).execute()
            log.info("[DIAG] Probe delete OK")
    except Exception as e:
        log.error("[DIAG] Probe upload FAILED: %s", e)


if __name__ == "__main__":
    main()
