# -*- coding: utf-8 -*-
"""Playwright 会话池（t28）：1—2 并发、统一 UA/视口、拦掉图片字体媒体、超时与重试。

为什么要有池：Playwright 起一个 browser 约 300—800ms，每条请求都起一次会把限速省下的时间
全赔进去。这里维护**单例 browser + 每请求一个 context**（context 隔离 cookie/localStorage，
互不污染），并发由信号量卡在 1—2，避免把对方站点和自己内存一起打爆。

浏览器二进制：优先用 Playwright 自带 chromium；本机没下载时自动退到**已安装的 Chrome/Edge**
（`channel=`）。这不是绕过什么，就是用本机已有的浏览器内核渲染，行为一致、还省 150MB 下载。

进程退出兜底：`atexit` + `__del__` 双保险关 browser，并断开 playwright 连接，避免 chrome 僵尸。
"""

from __future__ import annotations

import atexit
import threading
import time
from dataclasses import dataclass
from typing import Any, Mapping

DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
BLOCK_RESOURCES = ("image", "media", "font")
# 自带的 chromium 优先，其次本机 Chrome/Edge（channel 名由 Playwright 定义）
CHANNEL_CANDIDATES = (None, "chrome", "msedge")


@dataclass
class RenderResult:
    ok: bool
    html: str = ""
    status: int | None = None
    ms: int = 0
    error: str = ""
    url: str = ""
    final_url: str = ""
    channel: str = ""
    tries: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "status": self.status, "ms": self.ms, "error": self.error,
                "url": self.url, "final_url": self.final_url, "channel": self.channel,
                "tries": self.tries, "chars": len(self.html)}


class BrowserPool:
    """懒启动的浏览器池。线程安全；`close()` 后再次 render 会自动重启。"""

    def __init__(self, cfg: Mapping[str, Any] | None = None):
        c = dict(cfg or {})
        self.ua = str(c.get("user_agent") or DEFAULT_UA)
        self.headless = bool(c.get("headless", True))
        self.viewport = dict(c.get("viewport") or {"width": 1440, "height": 900})
        self.page_timeout_ms = int(c.get("page_timeout_ms") or 20000)
        self.total_timeout_ms = int(c.get("total_timeout_ms") or 45000)
        self.retries = int(c.get("retries") if c.get("retries") is not None else 2)
        self.max_concurrency = max(1, min(2, int(c.get("max_concurrency") or 2)))
        self.block_resources = tuple(c.get("block_resources") or BLOCK_RESOURCES)
        self.channels = tuple(c.get("channels") or CHANNEL_CANDIDATES)
        self._sem = threading.Semaphore(self.max_concurrency)
        self._lock = threading.Lock()
        self._pw = None
        self._browser = None
        self._channel: str = ""
        self._launch_errors: list[str] = []
        atexit.register(self.close)

    # -- 生命周期 -----------------------------------------------------------
    def _ensure(self) -> Any:
        with self._lock:
            if self._browser is not None:
                return self._browser
            from playwright.sync_api import sync_playwright

            if self._pw is None:
                self._pw = sync_playwright().start()
            last: Exception | None = None
            for ch in self.channels:
                try:
                    kwargs: dict[str, Any] = {"headless": self.headless,
                                              "args": ["--disable-blink-features=AutomationControlled",
                                                       "--no-first-run", "--no-default-browser-check"]}
                    if ch:
                        kwargs["channel"] = ch
                    self._browser = self._pw.chromium.launch(**kwargs)
                    self._channel = ch or "chromium"
                    return self._browser
                except Exception as e:  # noqa: BLE001
                    self._launch_errors.append(f"{ch or 'chromium'}: {type(e).__name__}: {str(e)[:120]}")
                    last = e
            raise RuntimeError("浏览器启动失败：" + "；".join(self._launch_errors[-3:]) if last else "浏览器启动失败")

    def close(self) -> None:
        with self._lock:
            try:
                if self._browser is not None:
                    self._browser.close()
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._browser = None
            try:
                if self._pw is not None:
                    self._pw.stop()
            except Exception:  # noqa: BLE001
                pass
            finally:
                self._pw = None

    def __del__(self):  # pragma: no cover
        try:
            self.close()
        except Exception:  # noqa: BLE001
            pass

    # -- 渲染 ---------------------------------------------------------------
    def render(self, url: str, *, wait_selector: str | None = None,
               wait_until: str = "domcontentloaded", extra_wait_ms: int = 0,
               scroll: bool = False) -> RenderResult:
        """渲染一个页面，返回 HTML。整体超时 total_timeout_ms，页级 page_timeout_ms。"""
        t0 = time.time()
        deadline = t0 + self.total_timeout_ms / 1000.0
        tries = 0
        last_err = ""
        acquired = self._sem.acquire(timeout=max(1.0, self.total_timeout_ms / 1000.0))
        if not acquired:
            return RenderResult(False, error="并发信号量等待超时", url=url, ms=int((time.time() - t0) * 1000))
        try:
            while tries <= self.retries:
                tries += 1
                if time.time() > deadline:
                    last_err = last_err or "整体超时"
                    break
                ctx = None
                try:
                    browser = self._ensure()
                    ctx = browser.new_context(
                        user_agent=self.ua, viewport=self.viewport,
                        locale="zh-CN", timezone_id="Asia/Shanghai",
                        ignore_https_errors=True,
                    )
                    ctx.set_default_timeout(self.page_timeout_ms)
                    page = ctx.new_page()
                    if self.block_resources:
                        page.route("**/*", lambda route: (
                            route.abort() if route.request.resource_type in self.block_resources
                            else route.continue_()))
                    resp = page.goto(url, wait_until=wait_until,
                                     timeout=min(self.page_timeout_ms, int((deadline - time.time()) * 1000)))
                    status = resp.status if resp is not None else None
                    if wait_selector:
                        try:
                            page.wait_for_selector(wait_selector, timeout=self.page_timeout_ms)
                        except Exception as e:  # noqa: BLE001
                            last_err = f"等待选择器超时（{wait_selector}）：{type(e).__name__}"
                    if scroll:
                        page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
                        page.wait_for_timeout(300)
                    if extra_wait_ms:
                        page.wait_for_timeout(extra_wait_ms)
                    html = page.content()
                    ok = bool(html) and (status is None or status < 400)
                    ms = int((time.time() - t0) * 1000)
                    if ok:
                        return RenderResult(True, html=html, status=status, ms=ms, url=url,
                                            final_url=page.url, channel=self._channel, tries=tries)
                    last_err = last_err or f"HTTP {status}"
                except Exception as e:  # noqa: BLE001
                    last_err = f"{type(e).__name__}: {str(e)[:160]}"
                finally:
                    try:
                        if ctx is not None:
                            ctx.close()
                    except Exception:  # noqa: BLE001
                        pass
                time.sleep(min(2 ** (tries - 1) * 0.5, 4.0))   # 指数退避
            return RenderResult(False, error=last_err or "渲染失败", url=url,
                                ms=int((time.time() - t0) * 1000), channel=self._channel, tries=tries)
        finally:
            self._sem.release()

    def info(self) -> dict[str, Any]:
        return {"channel": self._channel or "(未启动)",
                "launched": self._browser is not None,
                "max_concurrency": self.max_concurrency,
                "page_timeout_ms": self.page_timeout_ms,
                "total_timeout_ms": self.total_timeout_ms,
                "retries": self.retries,
                "block_resources": list(self.block_resources),
                "launch_errors": self._launch_errors[-3:]}


_POOL: BrowserPool | None = None
_POOL_LOCK = threading.Lock()


def get_pool(cfg: Mapping[str, Any] | None = None) -> BrowserPool:
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = BrowserPool(cfg)
        return _POOL


def close_pool() -> None:
    global _POOL
    with _POOL_LOCK:
        if _POOL is not None:
            _POOL.close()
            _POOL = None
