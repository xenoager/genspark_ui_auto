from __future__ import annotations

import time
import logging
from dataclasses import dataclass
from pathlib import Path
import re
from urllib.parse import urljoin
from typing import Optional

from playwright.sync_api import sync_playwright, Playwright, BrowserContext, Page, TimeoutError as PwTimeoutError


log = logging.getLogger("genspark-auto")

@dataclass
class Viewport:
    width: int
    height: int


@dataclass
class Timeouts:
    ready: int
    download: int
    viewer_open: int


class GensparkClient:
    def __init__(
        self,
        url: str,
        profile_dir: str,
        headless: bool,
        login_grace_seconds: int,
        viewport: ViewportConfig,
        timeouts_ms: TimeoutsConfig,
        selectors: SelectorsConfig,
        downloads_dir: str,
        browser_channel: str = 'chromium',
        executable_path: Optional[str] = None,
        artifacts_dir: Optional[str] = None,
    ):
        self.url = url
        self.profile_dir = profile_dir
        self.headless = headless
        self.login_grace_seconds = int(login_grace_seconds)
        self.browser_channel = browser_channel
        self.executable_path = executable_path
        self.viewport = Viewport(width=viewport.width, height=viewport.height)
        self.to = Timeouts(
            ready=timeouts_ms.ready,
            download=timeouts_ms.download,
            viewer_open=timeouts_ms.viewer_open,
        )

        self.sel_prompt_input = selectors.prompt_input
        self.sel_send_button = selectors.send_button

        self.sel_result_items = selectors.result_items
        self.sel_result_item_image = selectors.result_item_image

        self.sel_direct_download_button = selectors.direct_download_button
        self.sel_viewer_download_button = selectors.viewer_download_button
        self.sel_viewer_main_image = selectors.viewer_main_image

        # 비율(Aspect Ratio) 선택 UI
        self.sel_aspect_ratio_button = selectors.aspect_ratio_button
        self.sel_ratio_option = selectors.ratio_option
        self.sel_ratio_label = selectors.ratio_label

        self.downloads_dir = downloads_dir
        self.artifacts_dir = Path(artifacts_dir or downloads_dir)

        self._pw: Optional[Playwright] = None
        self._ctx: Optional[BrowserContext] = None
        self._page: Optional[Page] = None

    def start(self):
        if self._pw:
            return
        self._pw = sync_playwright().start()
        Path(self.profile_dir).mkdir(parents=True, exist_ok=True)
        launch_kwargs = {
            'user_data_dir': self.profile_dir,
            'headless': self.headless,
            'accept_downloads': True,
            'viewport': {'width': self.viewport.width, 'height': self.viewport.height},
        }
        if getattr(self, 'browser_channel', None) and self.browser_channel != 'chromium':
            launch_kwargs['channel'] = self.browser_channel
        if getattr(self, 'executable_path', None):
            launch_kwargs['executable_path'] = self.executable_path
        self._ctx = self._pw.chromium.launch_persistent_context(**launch_kwargs)
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._page.goto(self.url, wait_until="domcontentloaded")
        if self.login_grace_seconds > 0:
            log.info(f"[LOGIN] 수동 로그인/2FA 유예 {self.login_grace_seconds}s (필요 없으면 config에서 0으로)")
            time.sleep(self.login_grace_seconds)
            log.info("[LOGIN] 유예 종료")

        # 로그인 완료 후 UI가 준비되면(입력창 보이면) 비율을 9:16으로 고정
        # - UI 업데이트/로딩 지연으로 입력창이 늦게 뜨는 케이스가 있어, 실패해도 전체 플로우는 진행합니다.
        try:
            self._page.wait_for_selector(self.sel_prompt_input, timeout=self.to.ready)
        except Exception:
            pass

        ok = self.ensure_aspect_ratio(target="9:16", max_wait_s=30)
        if not ok:
            log.warning(f"[RATIO] 9:16 비율 설정 실패(계속 진행). selector={self.sel_aspect_ratio_button}")

    def ensure_aspect_ratio(self, target: str = "9:16", max_wait_s: int = 20) -> bool:
        """Genspark UI에서 이미지 비율을 target(기본 9:16)로 맞춥니다.

        - 팝오버가 뜨는 구조라 UI 타이밍에 민감합니다.
        - 여러 번 재시도하고, 실패해도 전체 플로우를 멈추지 않도록 bool로 반환합니다.
        """
        page = self.page
        btn_sel = self.sel_aspect_ratio_button
        opt_sel = self.sel_ratio_option
        label_sel = self.sel_ratio_label

        # UI가 완전히 로딩되기 전에 selector가 0개로 나오는 케이스가 자주 발생합니다.
        # 특히 자동화 시작 직후(로그인 직후)에는 하단 model-select-bar가 늦게 붙습니다.
        # max_wait_s 동안 버튼이 나타날 때까지 폴링 후 진행합니다.
        deadline = time.time() + max_wait_s
        while time.time() < deadline:
            if page.locator(btn_sel).count() > 0:
                break
            # 하단 바가 화면 밖에 있으면 DOM 업데이트가 늦게 일어나는 경우가 있어 한번 스크롤
            try:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            except Exception:
                pass
            time.sleep(0.25)

        for attempt in range(1, 4):
            try:
                # 혹시 열려있는 팝오버/오버레이 닫기
                page.keyboard.press("Escape")
                time.sleep(0.1)

                btn = page.locator(btn_sel).first
                if btn.count() == 0:
                    log.warning(f"[RATIO] 비율 버튼 미탐지 selector={btn_sel}")
                    return False

                # 팝오버 열기
                try:
                    btn.scroll_into_view_if_needed(timeout=3000)
                except Exception:
                    pass
                btn.click(timeout=5000)

                # 옵션 탐색
                opt = page.locator(opt_sel).filter(has_text=target).first
                opt.wait_for(state="visible", timeout=8000)

                # 이미 선택되어 있으면 그냥 닫기
                selected = page.locator(f"{opt_sel}.selected").filter(has_text=target)
                if selected.count() > 0 and selected.first.is_visible():
                    page.keyboard.press("Escape")
                    log.info(f"[RATIO] 이미 {target}로 설정되어 있습니다")
                    return True

                # 선택
                try:
                    opt.scroll_into_view_if_needed(timeout=3000)
                except Exception:
                    pass
                opt.click(timeout=5000)
                time.sleep(0.2)

                # 검증: 다시 열어서 selected 확인
                page.keyboard.press("Escape")
                time.sleep(0.1)
                btn.click(timeout=5000)
                selected2 = page.locator(f"{opt_sel}.selected").filter(has_text=target)
                ok = selected2.count() > 0
                page.keyboard.press("Escape")

                if ok:
                    log.info(f"[RATIO] 설정 완료: {target}")
                    return True

                log.warning(f"[RATIO] 설정 검증 실패 attempt={attempt} (다시 시도)")

            except Exception as e:
                log.warning(f"[RATIO] 설정 실패 attempt={attempt}: {e}")
                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
                time.sleep(0.4)

        log.warning(f"[RATIO] 최종 실패: {target}")
        return False

    def stop(self):
        try:
            if self._ctx:
                self._ctx.close()
        finally:
            self._ctx = None
            self._page = None
            if self._pw:
                self._pw.stop()
            self._pw = None

    @property
    def page(self) -> Page:
        assert self._page is not None, "GensparkClient not started. Call start() first."
        return self._page

    def _count_results(self) -> int:
        try:
            return self.page.locator(self.sel_result_items).count()
        except Exception:
            return 0

    def _get_result_item_src(self, item) -> str:
        """결과 카드에서 대표 이미지 src 추출.

        - 카드 안에 img가 2개 이상(프리뷰/숨김)인 경우가 있어 selector 기반으로 최대한 안정적으로 가져온다.
        - src가 늦게 붙는 경우가 있으니 예외/빈 문자열은 허용한다.
        """
        try:
            # config에서 result_item_image를 img[src*='/api/files/'] 같은 형태로 지정하는 것을 권장.
            img = item.locator(self.sel_result_item_image).first
            src = img.get_attribute("src") or ""
            if src:
                return src
        except Exception:
            pass

        # fallback: 카드 내부에서 /api/files/ 포함한 img를 다시 탐색
        try:
            img = item.locator("img[src*='/api/files/']").first
            return img.get_attribute("src") or ""
        except Exception:
            return ""

    def _collect_recent_result_srcs(self, limit: int = 12) -> set:
        """최근 결과 카드들의 src set을 수집한다."""
        srcs = set()
        try:
            items = self.page.locator(self.sel_result_items)
            count = items.count()
            start = max(0, count - max(1, int(limit)))
            for i in range(start, count):
                src = self._get_result_item_src(items.nth(i))
                if src:
                    srcs.add(src)
        except Exception:
            pass
        return srcs

    def _wait_for_new_result_index(self, before_srcs: set, timeout_ms: int = 240000, scan_limit: int = 12):
        """새로 생성된 결과 카드 인덱스를 반환.

        count 증가 방식은 UI 리렌더/정렬/지연 상황에서 불안정할 수 있어,
        최근 카드들의 img src 집합을 비교해서 '새 src'를 찾는다.
        """
        start = time.time()
        items = self.page.locator(self.sel_result_items)
        last_count = 0

        while (time.time() - start) * 1000 < timeout_ms:
            try:
                count = items.count()
                last_count = max(last_count, count)
                start_i = max(0, count - max(1, int(scan_limit)))
                # 뒤에서부터 훑어 가장 최근 새 결과를 선택
                for i in range(count - 1, start_i - 1, -1):
                    src = self._get_result_item_src(items.nth(i))
                    if src and src not in before_srcs:
                        return i
            except Exception:
                pass

            self.page.wait_for_timeout(800)

        # timeout: 최후의 수단 - count가 늘었다면 마지막 것을 반환
        try:
            final_count = items.count()
            if final_count > 0:
                return final_count - 1
        except Exception:
            pass
        return None

    def _screenshot(self, name: str):
        try:
            ts = int(time.time())
            self.artifacts_dir.mkdir(parents=True, exist_ok=True)
            path = self.artifacts_dir / f"{name}_{ts}.png"
            self.page.screenshot(path=str(path), full_page=True)
        except Exception:
            pass

    def _close_any_overlay(self):
        # ESC 몇 번으로 모달/뷰어 닫히는 경우가 많아서 안전하게 처리
        try:
            self.page.keyboard.press("Escape")
            self.page.keyboard.press("Escape")
        except Exception:
            pass

    def generate_and_download_one(self, prompt: str, id_value: str, k: int) -> Path:
        page = self.page
        self._close_any_overlay()
        prompt_preview = (prompt[:120] + "…") if len(prompt) > 120 else prompt
        t0 = time.monotonic()
        log.info(f"[STAGE] 시작 id={id_value} k={k} prompt='{prompt_preview}'")

        items = page.locator(self.sel_result_items)
        before_count = self._count_results()
        log.info(f"[STAGE] 현재 결과 개수={before_count}")
        # 최근 결과들의 src를 기록해두면, DOM 리렌더/재정렬/여러 카드 동시 생성 상황에서도
        # "새로 생긴" 결과를 더 안정적으로 찾을 수 있다.
        before_srcs = set()
        try:
            start_i = max(0, before_count - 12)
            for i in range(start_i, before_count):
                s = self._get_result_item_src(items.nth(i))
                if s:
                    before_srcs.add(s)
        except Exception:
            # src 기반 판별이 실패해도 count 기반 fallback이 있으므로 무시
            pass

        # 1) 프롬프트 입력
        page.wait_for_selector(self.sel_prompt_input, timeout=30_000)
        page.click(self.sel_prompt_input, timeout=10_000)
        page.fill(self.sel_prompt_input, "")
        page.fill(self.sel_prompt_input, prompt)

        # 2) 전송(Enter 대신 버튼 클릭이 안정적)
        log.info("[STAGE] 전송 버튼 클릭")
        page.click(self.sel_send_button, timeout=10_000)

        # 3) 새 결과(카드/썸네일) 대기: src 기반 판별 우선, 안 되면 count 증가 fallback
        new_idx = self._wait_for_new_result_index(before_srcs)
        if new_idx is None:
            # count 증가 fallback
            end = time.time() + (self.to.ready / 1000.0)
            while time.time() < end:
                cur = self._count_results()
                if cur > before_count:
                    new_idx = before_count
                    break
                time.sleep(0.5)

        if new_idx is None:
            self._screenshot(f"timeout_no_new_result_{id_value}_{k}")
            raise TimeoutError("새 결과가 나타나지 않았습니다. result_items 셀렉터/생성 플로우 확인 필요.")

        item = items.nth(new_idx)
        item.scroll_into_view_if_needed(timeout=10_000)

        # 4) (가능하면) 카드 내부 '직접 다운로드' 버튼으로 시도
        direct_btn = item.locator(self.sel_direct_download_button)
        if direct_btn.count() > 0:
            log.info("[STAGE] 카드 내부 직접 다운로드 버튼으로 다운로드 시도")
            try:
                return self._download_via_button(direct_btn.first, id_value, k)
            except Exception as e:
                # 버튼이 있어도 다운로드 이벤트가 발생하지 않는 케이스가 있음(간헐)
                log.warning(f"[STAGE] 카드 직접 다운로드 실패 → 뷰어 방식으로 재시도: {type(e).__name__}")

        # 5) 결과 이미지 클릭 → 뷰어 열기 → 다운로드 버튼 클릭
        img = item.locator(self.sel_result_item_image).first
        try:
            img.click(timeout=10_000)
        except Exception:
            # 카드 자체 클릭 fallback
            item.click(timeout=10_000)

        # 6) 뷰어에서 3단계로 다운로드 시도
        #    1) 다운로드 버튼(역할/텍스트/셀렉터)
        #    2) 버튼 좌표 클릭
        #    3) 최후: 이미지 src를 직접 GET 해서 저장(가장 안정적)
        log.info("[STAGE] 뷰어 다운로드 시도(버튼→좌표→URL)")
        return self._download_from_viewer(id_value, k)

    def _download_via_button(self, btn, id_value: str, k: int, timeout_ms: int | None = None) -> Path:
        page = self.page
        suggested = None
        try:
            log.info("[DOWNLOAD] 다운로드 시작(버튼)")
            t = timeout_ms or self.to.download
            with page.expect_download(timeout=t) as dlinfo:
                btn.click(timeout=10_000)
            dl = dlinfo.value
            suggested = dl.suggested_filename
            ext = ".jpg"
            if suggested and "." in suggested:
                ext = "." + suggested.split(".")[-1].lower()
                if len(ext) > 5:
                    ext = ".jpg"
            target = self.downloads_dir / f"{id_value}_{k}_{int(time.time())}{ext}"
            self.downloads_dir.mkdir(parents=True, exist_ok=True)
            dl.save_as(str(target))
            log.info(f"[DOWNLOAD] 저장 완료: {target}")
            return target
        except Exception:
            self._screenshot(f"download_fail_btn_{id_value}_{k}")
            raise

    def _pick_visible(self, locator, prefer_last: bool = True, max_n: int = 25):
        # Return a visible locator element (or None)
        try:
            n = locator.count()
        except Exception:
            return None
        if n <= 0:
            return None
        n = min(n, max_n)
        idxs = range(n - 1, -1, -1) if prefer_last else range(n)
        for i in idxs:
            el = locator.nth(i)
            try:
                if el.is_visible():
                    return el
            except Exception:
                continue
        return None

    def _pick_largest_visible_image(self, locator, max_n: int = 25):
        # Pick the largest visible image-like element by bounding box area
        try:
            n = locator.count()
        except Exception:
            return None
        if n <= 0:
            return None
        n = min(n, max_n)
        best = None
        best_area = -1.0
        for i in range(n):
            el = locator.nth(i)
            try:
                if not el.is_visible():
                    continue
                box = el.bounding_box()
                if not box:
                    continue
                area = float(box.get('width', 0)) * float(box.get('height', 0))
                if area > best_area:
                    best_area = area
                    best = el
            except Exception:
                continue
        return best

    def _download_from_viewer(self, id_value: str, k: int) -> Path:
        """다운로드: (A) 버튼 -> (B) 이미지 좌표 -> (C) 이미지 URL 직접 fetch"""
        page = self.page

        # 뷰어는 dialog로 뜨기도 하고(구버전), 그냥 인라인/오버레이로 뜨기도 합니다(신버전).
        # 따라서 dialog만 기다리면 간헐적으로 타임아웃이 납니다.
        try:
            page.wait_for_selector(
                "div[role='dialog'], div.image-inter-overlay, button.download-button, img[src*='/api/files/'], img[src*='genspark.ai/api/files']",
                state="visible",
                timeout=self.to.viewer_open,
            )
        except Exception:
            log.warning("[STAGE] 뷰어 컨테이너 미탐지 → 버튼/좌표/URL fallback로 계속")

        # dialog가 실제로 보이면 그 안을 우선 스코프로 사용
        scope = page
        try:
            dlg = page.locator("div[role='dialog']").last
            if dlg.count() > 0 and dlg.is_visible():
                scope = dlg
        except Exception:
            pass

        # 버튼이 hover 후 나타나는 경우가 있어, 가장 큰 이미지를 hover 해줍니다.
        try:
            img_loc = scope.locator(
                "img[src*='/api/files/'], img[src*='genspark.ai/api/files'], " + self.sel_viewer_main_image
            )
            img = self._pick_largest_visible_image(img_loc)
            if img:
                try:
                    img.hover(timeout=2000)
                    page.wait_for_timeout(150)
                except Exception:
                    pass
        except Exception:
            pass

        # (A) 다운로드 버튼 클릭 시도
        btn_candidates = scope.locator(
            "div.image-inter-overlay button.download-button[title*='다운로드'], "
            "div.image-inter-overlay button.download-button, "
            "button.download-button[title*='다운로드'], "
            "button.download-button"
        )
        btn = self._pick_visible(btn_candidates, prefer_last=True)
        if btn:
            try:
                return self._download_via_button(btn, id_value, k)
            except Exception as e:
                log.warning(f"[STAGE] 버튼 다운로드 실패 → 좌표/URL fallback: {e}")

        # (B) 이미지 기반 좌표 클릭(버튼이 안 잡히는 UI 변형 대응)
        try:
            return self._download_via_coordinate_fallback(id_value, k)
        except Exception as e:
            log.warning(f"[STAGE] 좌표 다운로드 실패 → URL fallback: {e}")

        # (C) 이미지 src를 직접 fetch
        return self._download_via_image_src_fetch(scope, id_value, k)

    def _download_via_image_src_fetch(
        self, scope, id_value: str, k: int
    ) -> Path:
        # viewer/dialog 여부와 상관없이, 가장 큰 img(src=/api/files) 를 찾아 직접 다운로드합니다.
        img_loc = scope.locator(
            "img[src*='/api/files/'], img[src*='genspark.ai/api/files'], " + self.sel_viewer_main_image
        )
        img = self._pick_largest_visible_image(img_loc)
        if not img:
            raise RuntimeError("viewer_main_image not found")

        url = img.get_attribute("src")
        if not url:
            raise RuntimeError("viewer_main_image src missing")

        if url.startswith("/"):
            url = "https://www.genspark.ai" + url

        log.info(f"[DOWNLOAD] URL fetch: {url}")
        resp = self.context.request.get(url)
        if not resp.ok:
            raise RuntimeError(f"URL fetch failed: {resp.status}")

        target = self.downloads_dir / f"{id_value}_{k}_{int(time.time())}.png"
        target.write_bytes(resp.body())
        log.info(f"[DOWNLOAD] 저장 완료(URL): {target}")
        return target

    def _download_via_coordinate_fallback(self, id_value: str, k: int) -> Path:
        # UI가 바뀌어 다운로드 버튼이 locator로 안 잡힐 때,
        # 이미지 하단 버튼 영역을 좌표로 2번 시도합니다(하단 중앙 -> 하단 우측).
        page = self.page

        img_loc = page.locator(
            "img[src*='/api/files/'], img[src*='genspark.ai/api/files'], " + self.sel_viewer_main_image
        )
        img = self._pick_largest_visible_image(img_loc)
        if not img:
            raise RuntimeError("viewer image not found for coordinate fallback")

        try:
            img.hover(timeout=2000)
            page.wait_for_timeout(150)
        except Exception:
            pass

        box = img.bounding_box()
        if not box:
            raise RuntimeError("viewer image has no bounding box")

        candidates = [
            (0.50, 0.92),  # 하단 중앙(신 UI에서 다운로드 버튼이 여기로 오는 경우 많음)
            (0.92, 0.92),  # 하단 우측(구 UI/변형 대응)
        ]

        last_err = None
        for rx, ry in candidates:
            x = box["x"] + box["width"] * rx
            y = box["y"] + box["height"] * ry
            try:
                with page.expect_download(timeout=self.to.download) as dl_info:
                    page.mouse.click(x, y)
                dl = dl_info.value
                target = self.downloads_dir / f"{id_value}_{k}_{int(time.time())}.png"
                dl.save_as(str(target))
                log.info(f"[DOWNLOAD] 저장 완료(좌표 {rx:.2f},{ry:.2f}): {target}")
                return target
            except Exception as e:
                last_err = e
                continue

        raise last_err or RuntimeError("coordinate fallback failed")
