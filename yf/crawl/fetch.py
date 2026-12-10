# -*- coding: utf-8 -*-
"""三级取数（t28）：HTTP(requests) → Playwright 渲染 → 缓存/fixture。

**顺序说明（与任务书写法的一处有意偏差，写清理由）**：
任务书的三级是「HTTP → Playwright → 缓存/fixture」，但那样缓存永远只在**全失败**时才用，
「第三次抓同一页命中缓存」就不可能发生（验收 C）。这里的实际顺序是：

    0. 新鲜缓存（TTL 内）        → x_fetch_path = "cache"      ← 省请求、也证明限速+缓存生效
    1. HTTP requests            → x_fetch_path = "http"
    2. Playwright 渲染          → x_fetch_path = "playwright"   ← JS 渲染页 / 反爬壳页
    3. 过期缓存 / fixture       → x_fetch_path = "cache_stale" / "fixture"

冷启动仍严格是「HTTP → Playwright → 兜底」，语义没变；只是**成功的抓取会被记住**。
每次都要最新数据时传 `force_refresh=True`（跳过第 0 步）。

三级都失败时**不返回空对象**：返回 `ok=False` 的 Outcome，`gaps` 里逐级写失败原因，
由调用方决定是降级出稿还是报错。
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import requests

from .session import BrowserPool, get_pool
from .throttle import DEFAULT_UA, Throttle

# 命中缓存的路径标签
PATHS = ("cache", "http", "playwright", "cache_stale", "fixture", "none")


@dataclass
class FetchOutcome:
    ok: bool
    url: str = ""
    fetch_path: str = "none"
    html: str = ""
    http_status: int | None = None
    ms: int = 0
    error: str = ""
    source_name: str = ""
    gaps: list[dict] = field(default_factory=list)
    tries: int = 0
    channel: str = ""
    from_config: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "url": self.url, "fetch_path": self.fetch_path,
                "http_status": self.http_status, "ms": self.ms, "error": self.error,
                "source": self.source_name, "tries": self.tries, "channel": self.channel,
                "chars": len(self.html), "gaps": self.gaps}


# --------------------------------------------------------------------------- 缓存


class CrawlCache:
    """按 URL 落盘缓存（HTML + meta），TTL 内直接复用。"""

    def __init__(self, root: Path, ttl_sec: float = 900.0):
        self.root = Path(root)
        self.ttl = float(ttl_sec)
        self.root.mkdir(parents=True, exist_ok=True)

    def _paths(self, url: str) -> tuple[Path, Path]:
        h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
        return self.root / f"{h}.html", self.root / f"{h}.json"

    def get(self, url: str) -> tuple[str, dict] | None:
        p_html, p_meta = self._paths(url)
        if not (p_html.is_file() and p_meta.is_file()):
            return None
        try:
            meta = json.loads(p_meta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        age = time.time() - float(meta.get("saved_at") or 0)
        html = p_html.read_text(encoding="utf-8", errors="replace")
        meta["age_sec"] = round(age, 1)
        meta["fresh"] = age <= self.ttl
        return html, meta

    def put(self, url: str, html: str, *, fetch_path: str, status: int | None) -> None:
        p_html, p_meta = self._paths(url)
        p_html.write_text(html, encoding="utf-8")
        p_meta.write_text(json.dumps({"url": url, "saved_at": time.time(),
                                      "fetch_path": fetch_path, "status": status},
                                     ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- 三级取数


def _http_get(url: str, *, throttle: Throttle, ua: str, timeout: tuple[float, float],
              headers: Mapping[str, str] | None = None,
              encoding: str | None = None) -> tuple[bool, str, int | None, str, int]:
    allowed, why, waited = throttle.gate(url)
    if not allowed:
        return False, "", None, f"限速/robots/熔断拒绝：{why}", int(waited * 1000)
    t0 = time.time()
    try:
        r = requests.get(url, headers={"User-Agent": ua, **(headers or {})},
                         timeout=timeout, allow_redirects=True)
        ms = int((time.time() - t0) * 1000) + int(waited * 1000)
        ok = r.status_code < 400
        throttle.report(url, ok, r.status_code, "" if ok else f"HTTP {r.status_code}")
        # 编码优先级：源显式声明 > 响应头（r.encoding）> utf-8 兜底。
        # 新浪的港股/两融接口是 GBK，声明后不会花屏；requests 对无 charset 的响应默认 ISO-8859-1，不可信。
        enc = encoding or (r.encoding if (r.encoding and r.encoding.lower() not in ("iso-8859-1",)) else None)
        text = r.content.decode(enc or "utf-8", errors="replace")
        return ok, text, r.status_code, "" if ok else f"HTTP {r.status_code}", ms
    except Exception as e:  # noqa: BLE001
        ms = int((time.time() - t0) * 1000) + int(waited * 1000)
        throttle.report(url, False, None, f"{type(e).__name__}")
        return False, "", None, f"{type(e).__name__}: {str(e)[:120]}", ms


def fetch_source(src: Mapping[str, Any], *, throttle: Throttle, pool: BrowserPool | None = None,
                 cache: CrawlCache | None = None, offline: bool = False,
                 force_refresh: bool = False, defaults: Mapping[str, Any] | None = None,
                 fixture_html: str | None = None) -> FetchOutcome:
    """抓一个源。返回 Outcome；三级都失败时 ok=False 且 gaps 逐级记录。"""
    d = dict(defaults or {})
    name = str(src.get("name") or "unnamed")
    url = str(src.get("url") or "")
    mode = str(src.get("mode") or "auto").lower()          # auto | http | playwright
    gaps: list[dict] = []
    src_label = {"field": f"crawl.{name}", "reason": "", "impact": "该源降级"}

    if offline:
        if cache is not None:
            got = cache.get(url)
            if got:
                html, meta = got
                return FetchOutcome(True, url=url, fetch_path="cache_stale", html=html,
                                    http_status=meta.get("status"), error="离线模式读缓存",
                                    source_name=name, gaps=gaps)
        if fixture_html:
            return FetchOutcome(True, url=url, fetch_path="fixture", html=fixture_html,
                                error="离线模式读 fixture", source_name=name, gaps=gaps)
        gaps.append({**src_label, "reason": "离线且无缓存/fixture"})
        return FetchOutcome(False, url=url, fetch_path="none", error="离线且无缓存/fixture",
                            source_name=name, gaps=gaps)

    # 0) 新鲜缓存
    if cache is not None and not force_refresh:
        got = cache.get(url)
        if got and got[1].get("fresh"):
            html, meta = got
            return FetchOutcome(True, url=url, fetch_path="cache", html=html,
                                http_status=meta.get("status"), ms=0,
                                error=f"命中缓存（{meta.get('age_sec')}s 前）", source_name=name,
                                gaps=gaps)

    ua = str(src.get("user_agent") or d.get("user_agent") or DEFAULT_UA)
    timeout = (float(src.get("connect_timeout") or d.get("connect_timeout") or 6),
               float(src.get("read_timeout") or d.get("read_timeout") or 20))
    # 逐源显式声明：render: true 等价于 require_render / mode=playwright。
    # 纪律：HTTP 能拿到的（港股快照、腾讯分时、新闻列表）一律 render: false，
    # 别把 4—6 秒的渲染成本摊到整条链上。
    must_render = bool(src.get("render") if src.get("render") is not None else False) \
        or bool(src.get("require_render") or mode == "playwright")

    # 1) HTTP
    if not must_render:
        ok, text, status, err, ms = _http_get(url, throttle=throttle, ua=ua, timeout=timeout,
                                             headers=src.get("headers") or {},
                                             encoding=src.get("encoding"))
        # 空壳页判定只对 HTML 有意义：JSON / JSONP / 变量赋值型文本接口（腾讯 min_data、东财 datacenter）
        # 天然很短，曾被误判成空壳页，白跑一次 Playwright（而且渲染后拿不到 JSON，直接 0 行）。
        mode_parse = str(src.get("mode_parse") or "")
        text_mode = mode_parse in ("json", "sina_hq")
        need_js = (_looks_like_shell(text) if (ok and not text_mode) else False)
        if ok and not need_js:
            if cache is not None:
                cache.put(url, text, fetch_path="http", status=status)
            return FetchOutcome(True, url=url, fetch_path="http", html=text, http_status=status,
                                ms=ms, source_name=name, gaps=gaps)
        gaps.append({**src_label, "reason": ("HTTP 返回空壳页（疑似 JS 渲染）" if (ok and need_js)
                                             else f"HTTP 失败：{err}")})
        if ok and need_js:
            err = "HTTP 返回空壳页"
        last_http_err = err
    else:
        gaps.append({**src_label, "reason": "配置为 require_render，跳过 HTTP"})
        last_http_err = "skip"

    # 2) Playwright 渲染
    allowed, why, _ = throttle.gate(url)
    if not allowed:
        gaps.append({**src_label, "reason": f"Playwright 前被拒：{why}"})
    else:
        pool = pool or get_pool(src.get("browser") or d)
        t0 = time.time()
        res = pool.render(url, wait_selector=src.get("wait_selector"),
                          wait_until=str(src.get("wait_until") or "domcontentloaded"),
                          extra_wait_ms=int(src.get("extra_wait_ms") or 0),
                          scroll=bool(src.get("scroll")))
        throttle.report(url, res.ok, res.status, res.error)
        if res.ok:
            if cache is not None:
                cache.put(url, res.html, fetch_path="playwright", status=res.status)
            gaps.append({**src_label, "reason": f"HTTP 未成（{last_http_err}），已用 Playwright 渲染成功"})
            return FetchOutcome(True, url=url, fetch_path="playwright", html=res.html,
                                http_status=res.status, ms=int((time.time() - t0) * 1000),
                                source_name=name, gaps=gaps, tries=res.tries, channel=res.channel)
        gaps.append({**src_label, "reason": f"Playwright 失败：{res.error}"})

    # 3) 过期缓存 / fixture
    if cache is not None:
        got = cache.get(url)
        if got:
            html, meta = got
            gaps.append({**src_label, "reason": f"网络失败，用过期缓存（{meta.get('age_sec')}s 前）"})
            return FetchOutcome(True, url=url, fetch_path="cache_stale", html=html,
                                http_status=meta.get("status"), source_name=name, gaps=gaps)
    if fixture_html:
        gaps.append({**src_label, "reason": "网络失败，用 fixture"})
        return FetchOutcome(True, url=url, fetch_path="fixture", html=fixture_html,
                            source_name=name, gaps=gaps)

    gaps.append({**src_label, "reason": "三级取数全部失败（HTTP / Playwright / 缓存与 fixture 均不可用）"})
    return FetchOutcome(False, url=url, fetch_path="none", error="三级取数全部失败",
                        source_name=name, gaps=gaps)


def _looks_like_shell(html: str) -> bool:
    """判断是否「空壳页」：HTML 很短、或正文极少而脚本极多 → 需要 JS 渲染。"""
    if not html:
        return True
    low = html.lower()
    body_len = len(html)
    script_len = sum(len(m) for m in _SCRIPT_RE.findall(low)) if (m := _SCRIPT_RE.search(low)) else 0
    has_app_root = any(k in low for k in ('id="app"', "id='app'", 'id="root"', "id='root'", "__next", "vite"))
    return body_len < 5000 or (script_len > 0 and body_len < 20000) or (has_app_root and body_len < 30000)


import re  # noqa: E402  (放后面避免打乱上面的可读性)

_SCRIPT_RE = re.compile(r"<script[^>]*>.*?</script>", re.S)


def url_of(src: Mapping[str, Any]) -> str:
    return str(src.get("url") or "")


def domain_of(url: str) -> str:
    return urllib.parse.urlsplit(url).netloc.lower()
