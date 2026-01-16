from __future__ import annotations

import logging
import shutil
from pathlib import Path

def clear_dir(dir_path: str | Path, keep_names: set[str] | None = None) -> None:
    """
    dir_path 아래의 파일/폴더를 삭제합니다. (dir_path 자체는 유지)
    keep_names: 삭제하지 않을 파일명들 (예: .gitkeep)
    """
    p = Path(dir_path)
    p.mkdir(parents=True, exist_ok=True)

    keep_names = keep_names or {".gitkeep"}

    removed = 0
    for child in p.iterdir():
        if child.name in keep_names:
            continue
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=False)
            else:
                child.unlink(missing_ok=True)
            removed += 1
        except Exception:
            logging.exception("[CLEAN] failed: %s", child)

    logging.info("[CLEAN] downloads cleared: %s (removed=%d)", str(p), removed)
