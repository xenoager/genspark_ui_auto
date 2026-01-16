from __future__ import annotations

from pathlib import Path
from PIL import Image

def ensure_jpg(src_path: Path, dst_path: Path) -> Path:
    """다운로드가 png/webp여도 최종 산출물은 jpg로 맞춤."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(src_path) as im:
            if im.mode in ("RGBA", "P"):
                im = im.convert("RGB")
            im.save(dst_path, format="JPEG", quality=95, optimize=True)
        return dst_path
    except Exception:
        # 변환 실패 시 원본 그대로 사용(최악의 경우)
        if src_path != dst_path:
            dst_path.write_bytes(src_path.read_bytes())
        return dst_path
