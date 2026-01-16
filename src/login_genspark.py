from __future__ import annotations

from playwright.sync_api import sync_playwright

from .config import load_config
from .logger import setup_logger


def run():
    cfg = load_config()
    log = setup_logger(cfg.project.log_level)

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=cfg.genspark.profile_dir,
            headless=False,
            accept_downloads=True,
            viewport={"width": cfg.genspark.viewport.width, "height": cfg.genspark.viewport.height},
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(cfg.genspark.url, wait_until="domcontentloaded")

        log.info("브라우저가 열렸습니다. Genspark 로그인 후, 이 콘솔 창에서 ENTER를 누르세요.")
        input()
        ctx.close()


if __name__ == "__main__":
    run()
