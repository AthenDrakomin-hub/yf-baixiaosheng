"""HTTP 层：会话复用 / UA / 超时 / 指数退避重试 / 令牌桶限频 / gzip / 失败落 fallback。

选型结论（详见 docs/tech-selection-collectors.md）：实时链路自研 requests 直连，不引入
akshare/efinance。原因：契约字段刚性、依赖轻、限频与降级必须自己控、离线 fixture 天然支持。

失败落 fallback 的顺序（契约 §10.4）：
    主源 → 备源 → last_good 缓存(stale) → fixture(stale) → 返回 ok=False
本文件负责网络层一环：`get()` 做重试与限频，`fallback()` 把 last_good/fixture 包成
FetchResult 返回，上层不必自己写 try/except 降级。
"""

from __future__ import annotations

import json
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import urlencode, urlsplit

import requests
from requests.adapters import HTTPAdapter

from .config import Config, get_config
from .util import now

__all__ = [
    "FetchResult",
    "TokenBucket",
    "HttpClient",
    "get_client",
    "reset_client",
    "parse_json_payload",
    "strip_json_prefix",
    "RAW_QUERY_KEYS",
]

_VAR_PREFIX_RE = re.compile(r"^\s*(?:var\s+\w+\s*=\s*|window\.\w+\s*=\s*|jsonpCallback\s*\(\s*)", re.I)
_TRAILING_RE = re.compile(r"[)\s;]*$")

# 这些查询参数由调用方预编码，不能再 urlencode 一次：
# 东财 datacenter 的 filter 形如 (TRADE_DATE%3D%272026-12-09%27)，二次编码会变成 %2527 直接返回空。
RAW_QUERY_KEYS = frozenset({"filter"})


def strip_json_prefix(text: str) -> str:
    """东财快讯是 `var ajaxResult={...}`，JSONP 是 `cb({...})`，统一剥掉外壳。"""
    t = (text or "").lstrip("\ufeff")
    t = _VAR_PREFIX_RE.sub("", t)
    t = _TRAILING_RE.sub("", t)
    return t


def parse_json_payload(text: str | None) -> Any:
    """尽力解析 JSON：先直解，再剥 var/JSONP 外壳。失败返回 None。"""
    if not text:
        return None
    for candidate in (text, strip_json_prefix(text)):
        try:
            return json.loads(candidate)
        except (json.JSONDecodeError, ValueError, TypeError):
            continue
    return None


class TokenBucket:
    """按 qps 限流 + 请求前抖动，线程安全。

    rate_per_sec 平均速率；burst 桶容量；jitter_ms 每次请求前随机 sleep（避免固定节奏被识别）。
    """

    def __init__(self, rate_per_sec: float = 4.0, burst: int = 4, jitter_ms: tuple[int, int] | None = (200, 500)):
        self.rate = max(0.05, float(rate_per_sec))
        self.capacity = max(1.0, float(burst))
        self.tokens = self.capacity
        self.jitter = jitter_ms or (0, 0)
        self._last = time.monotonic()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        t = time.monotonic()
        elapsed = t - self._last
        self._last = t
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)

    def acquire(self) -> float:
        """取一个令牌，必要时 sleep。返回实际等待秒数。"""
        waited = 0.0
        with self._lock:
            self._refill()
            if self.tokens < 1.0:
                need = (1.0 - self.tokens) / self.rate
                waited += need
                time.sleep(need)
                self._refill()
            self.tokens -= 1.0
        lo, hi = self.jitter
        if hi > 0:
            j = random.uniform(lo, hi) / 1000.0
            if j > 0:
                time.sleep(j)
                waited += j
        return waited


class _Breaker:
    """连续失败 N 次 → 熔断 open_sec 秒；半开时放一次试探。"""

    def __init__(self, threshold: int = 3, open_sec: float = 1800.0):
        self.threshold = max(1, int(threshold))
        self.open_sec = float(open_sec)
        self.failures = 0
        self.opened_at: float | None = None
        self.last_error: str | None = None
        self._lock = threading.Lock()

    @property
    def is_open(self) -> bool:
        with self._lock:
            if self.opened_at is None:
                return False
            if time.monotonic() - self.opened_at >= self.open_sec:
                self.opened_at = None
                self.failures = 0
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.opened_at = None

    def record_failure(self, err: str | None = None) -> None:
        with self._lock:
            self.failures += 1
            self.last_error = err
            if self.failures >= self.threshold and self.opened_at is None:
                self.opened_at = time.monotonic()


@dataclass
class FetchResult:
    """一次抓取的统一结果（成功 / 失败 / 降级三种形态共用）。"""

    ok: bool
    source_id: str = ""
    url: str = ""
    http_status: int | None = None
    latency_ms: int | None = None
    text: str | None = None
    json: Any = None
    error: str | None = None
    attempts: int = 0
    rate_limited: bool = False
    encoding: str | None = None
    from_fallback: bool = False
    fallback_origin: str | None = None
    fallback_envelope: dict | None = None
    meta: dict = field(default_factory=dict)

    @property
    def elapsed_ms(self) -> int | None:
        return self.latency_ms

    def describe(self) -> str:
        if self.ok:
            return f"{self.source_id} ok {self.http_status} {self.latency_ms}ms"
        if self.from_fallback:
            return f"{self.source_id} degraded->{self.fallback_origin} ({self.error})"
        return f"{self.source_id} FAIL {self.http_status} {self.error}"


class HttpClient:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or get_config()
        self._local = threading.local()
        self._buckets: dict[str, TokenBucket] = {}
        self._breakers: dict[str, _Breaker] = {}
        self._lock = threading.Lock()
        self.stats: dict[str, dict] = {}

    # -- 配置 ---------------------------------------------------------------
    @property
    def offline(self) -> bool:
        return self.cfg.offline

    def _bucket(self, host: str) -> TokenBucket:
        with self._lock:
            b = self._buckets.get(host)
            if b is not None:
                return b
            hosts = self.cfg.get("http.rate_limit.hosts", {}) or {}
            conf = hosts.get(host) or hosts.get("*") or self.cfg.get("http.rate_limit.default", {}) or {}
            jm = conf.get("jitter_ms") or [200, 500]
            b = TokenBucket(
                rate_per_sec=float(conf.get("rate_per_sec", 4.0)),
                burst=int(conf.get("burst", 4)),
                jitter_ms=(int(jm[0]), int(jm[1])) if isinstance(jm, (list, tuple)) and len(jm) >= 2 else (200, 500),
            )
            self._buckets[host] = b
            return b

    def _breaker(self, source_id: str) -> _Breaker:
        with self._lock:
            b = self._breakers.get(source_id)
            if b is None:
                b = _Breaker(
                    threshold=int(self.cfg.get("http.circuit.fail_threshold", 3)),
                    open_sec=float(self.cfg.get("http.circuit.open_sec", 1800)),
                )
                self._breakers[source_id] = b
            return b

    def _session(self) -> requests.Session:
        s = getattr(self._local, "session", None)
        if s is not None:
            return s
        s = requests.Session()
        adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=0)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        h = self.cfg.get("http", {}) or {}
        s.headers.update(
            {
                "User-Agent": h.get("user_agent") or "Mozilla/5.0",
                "Accept": h.get("accept") or "application/json, text/plain, */*",
                "Accept-Encoding": h.get("accept_encoding") or "gzip, deflate",
                "Connection": "keep-alive",
            }
        )
        self._local.session = s
        return s

    # -- 统计 ---------------------------------------------------------------
    def _bump(self, source_id: str, *, ok: bool, latency_ms: int | None, rate_limited: bool = False) -> None:
        s = self.stats.setdefault(source_id, {"requests": 0, "failures": 0, "rate_limited": 0, "latency_ms": []})
        s["requests"] += 1
        if not ok:
            s["failures"] += 1
        if rate_limited:
            s["rate_limited"] += 1
        if isinstance(latency_ms, int):
            s["latency_ms"].append(latency_ms)
            if len(s["latency_ms"]) > 50:
                s["latency_ms"] = s["latency_ms"][-50:]

    def summary(self) -> dict:
        out = {}
        for sid, s in self.stats.items():
            lat = s.get("latency_ms") or []
            out[sid] = {
                "requests": s["requests"],
                "failures": s["failures"],
                "rate_limited": s["rate_limited"],
                "avg_latency_ms": int(sum(lat) / len(lat)) if lat else None,
                "max_latency_ms": max(lat) if lat else None,
            }
        return out

    # -- 抓取 ---------------------------------------------------------------
    def get(
        self,
        url: str,
        *,
        source_id: str = "",
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        encoding: str | None = None,
        expect: str = "json",
        timeout: tuple[float, float] | None = None,
        allow_status: tuple[int, ...] = (),
        refer: str | None = None,
        save_raw: bool | None = None,
    ) -> FetchResult:
        """抓一次（含重试、限频、熔断）。不抛异常，失败返回 ok=False。"""
        sid = source_id or urlsplit(url).netloc
        full_url = self._build_url(url, params)
        if self.offline:
            return FetchResult(
                ok=False, source_id=sid, url=full_url,
                error="offline mode (YF_OFFLINE=1 / config.offline=true)",
                meta={"offline": True},
            )
        breaker = self._breaker(sid)
        if breaker.is_open:
            return FetchResult(
                ok=False, source_id=sid, url=full_url,
                error=f"circuit open for {sid}: {breaker.last_error or 'too many failures'}",
                meta={"circuit_open": True},
            )

        hcfg = self.http_of(sid)
        retry_cfg = hcfg.get("retry") or self.cfg.get("http.retry", {}) or {}
        max_attempts = max(1, int(retry_cfg.get("max_attempts", 3)))
        base = float(retry_cfg.get("backoff_base_sec", 0.6))
        factor = float(retry_cfg.get("backoff_factor", 2.0))
        cap = float(retry_cfg.get("backoff_max_sec", 8.0))
        jitter = float(retry_cfg.get("jitter_sec", 0.25))
        retry_status = set(int(x) for x in (retry_cfg.get("retry_status") or [429, 500, 502, 503, 504]))
        backoff_429 = [float(x) for x in (retry_cfg.get("backoff_429") or [])]
        treat_429_as_rate_limit = bool(self.cfg.get("http.circuit.treat_429_as_rate_limit", True))

        ct = float(hcfg.get("connect_timeout", 5.0))
        rt = float(hcfg.get("read_timeout", 15.0))
        to = timeout or (ct, rt)

        hdrs = dict(headers or {})
        ref = refer if refer is not None else hcfg.get("referer")
        if ref and "Referer" not in hdrs:
            hdrs["Referer"] = ref

        bucket = self._bucket(urlsplit(full_url).netloc)
        last_err: str | None = None
        attempts = 0
        rate_limited = False
        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            bucket.acquire()
            t0 = time.time()
            try:
                resp = self._session().get(full_url, headers=hdrs, timeout=to)
                latency = int((time.time() - t0) * 1000)
                status = resp.status_code
                text = self._decode(resp, encoding)
                if status in retry_status or (status >= 400 and status not in allow_status):
                    last_err = f"http {status}"
                    if status == 429:
                        rate_limited = True
                    self._bump(sid, ok=False, latency_ms=latency, rate_limited=status == 429)
                    retryable = status in retry_status
                    if retryable and attempt < max_attempts:
                        if status == 429 and backoff_429:
                            sleep_s = backoff_429[min(attempt - 1, len(backoff_429) - 1)]
                        else:
                            sleep_s = min(cap, base * (factor ** (attempt - 1)))
                        time.sleep(sleep_s + random.uniform(0, jitter))
                        continue
                    # 不可重试（404/403 等）→ 立刻返回，不浪费配额
                    if not (status == 429 and treat_429_as_rate_limit):
                        breaker.record_failure(last_err)
                    return FetchResult(
                        ok=False, source_id=sid, url=full_url, http_status=status, latency_ms=latency,
                        text=(text or "")[:4000] or None, error=last_err, attempts=attempt,
                        rate_limited=rate_limited, encoding=self._detect_encoding(resp, encoding),
                    )
                # 2xx：按期望类型解析
                payload = parse_json_payload(text) if expect == "json" else None
                if expect == "json" and payload is None:
                    self._bump(sid, ok=False, latency_ms=latency)
                    last_err = f"non-json payload ({len(text or '')} bytes)"
                    if attempt < max_attempts:
                        time.sleep(min(cap, base * (factor ** (attempt - 1))) + random.uniform(0, jitter))
                        continue
                    breaker.record_failure(last_err)
                    return FetchResult(
                        ok=False, source_id=sid, url=full_url, http_status=status, latency_ms=latency,
                        text=(text or "")[:2000], error=last_err, attempts=attempt,
                    )
                self._bump(sid, ok=True, latency_ms=latency)
                breaker.record_success()
                if save_raw is None:
                    save_raw = bool(self.cfg.get("http.save_raw", False))
                if save_raw:
                    self._save_raw(sid, text)
                return FetchResult(
                    ok=True, source_id=sid, url=full_url, http_status=status, latency_ms=latency,
                    text=text, json=payload, attempts=attempt, rate_limited=rate_limited,
                    encoding=self._detect_encoding(resp, encoding), meta={"bytes": len(text or "")},
                )
            except requests.exceptions.RequestException as e:
                latency = int((time.time() - t0) * 1000)
                last_err = f"{type(e).__name__}: {e}"[:300]
                self._bump(sid, ok=False, latency_ms=latency)
                if attempt < max_attempts:
                    time.sleep(min(cap, base * (factor ** (attempt - 1))) + random.uniform(0, jitter))
                    continue
            except Exception as e:  # noqa: BLE001 - 任何非预期异常都不许冒泡
                latency = int((time.time() - t0) * 1000)
                last_err = f"{type(e).__name__}: {e}"[:300]
                self._bump(sid, ok=False, latency_ms=latency)
                break
        breaker.record_failure(last_err)
        return FetchResult(
            ok=False, source_id=sid, url=full_url, error=last_err or "unknown error",
            attempts=attempts, rate_limited=rate_limited, meta={"circuit_open": breaker.is_open},
        )

    def get_json(self, url: str, **kw) -> FetchResult:
        kw.setdefault("expect", "json")
        return self.get(url, **kw)

    def get_text(self, url: str, **kw) -> FetchResult:
        kw["expect"] = "text"
        return self.get(url, **kw)

    # -- 失败落 fallback ----------------------------------------------------
    def fallback(self, kind: str, *, reason: str = "", prefer: str = "last_good") -> FetchResult | None:
        """网络全失败后的降级：last_good → fixture。返回带 fallback_envelope 的结果。"""
        from .cache import get_cache  # 延迟导入，避免循环

        cache = get_cache(self.cfg)
        order = [prefer, "fixture", "last_good"] if prefer == "last_good" else [prefer, "last_good", "fixture"]
        seen: set[str] = set()
        for origin in order:
            if origin in seen:
                continue
            seen.add(origin)
            hit = cache.last_good(kind) if origin == "last_good" else cache.load_fixture(kind)
            if hit is None:
                continue
            return FetchResult(
                ok=False, source_id=f"{kind}@{origin}", url="",
                error=reason or "network failed, degraded",
                from_fallback=True, fallback_origin=hit.origin,
                fallback_envelope=hit.envelope,
                meta={"age_sec": round(hit.age_sec, 1), "path": str(hit.path)},
            )
        return None

    # -- 内部 ---------------------------------------------------------------
    def http_of(self, source_id: str) -> dict:
        """源级 http 覆盖（timeout / retry / referer 可逐源配）。"""
        base = dict(self.cfg.get("http", {}) or {})
        src = self.cfg.source(source_id) or {}
        for k in ("connect_timeout", "read_timeout", "referer", "retry"):
            if k in src:
                if k == "retry" and isinstance(src[k], Mapping):
                    base["retry"] = {**(base.get("retry") or {}), **src[k]}
                else:
                    base[k] = src[k]
        return base

    @staticmethod
    def _build_url(url: str, params: Mapping[str, Any] | None) -> str:
        if not params:
            return url
        raw_parts = []
        normal: dict[str, Any] = {}
        for k, v in params.items():
            if v is None:
                continue
            if k in RAW_QUERY_KEYS:
                raw_parts.append(f"{k}={v}")
            else:
                normal[k] = v
        pieces = []
        if normal:
            pieces.append(urlencode(normal, doseq=True))
        pieces.extend(raw_parts)
        if not pieces:
            return url
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}{'&'.join(pieces)}"

    @staticmethod
    def _decode(resp: requests.Response, encoding: str | None) -> str:
        raw = resp.content or b""
        if encoding:
            try:
                return raw.decode(encoding, errors="replace")
            except (LookupError, UnicodeDecodeError):
                pass
        ctype = (resp.headers.get("Content-Type") or "").lower()
        m = re.search(r"charset=([\w\-]+)", ctype)
        if m:
            try:
                return raw.decode(m.group(1), errors="replace")
            except (LookupError, UnicodeDecodeError):
                pass
        for enc in ("utf-8", "gb18030"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")

    @staticmethod
    def _detect_encoding(resp: requests.Response, encoding: str | None) -> str | None:
        if encoding:
            return encoding
        ctype = (resp.headers.get("Content-Type") or "").lower()
        m = re.search(r"charset=([\w\-]+)", ctype)
        return m.group(1) if m else "utf-8"

    def _save_raw(self, source_id: str, text: str | None) -> None:
        if not text:
            return
        try:
            from .util import current_trade_date

            td = current_trade_date(holidays=self.cfg.holidays)
            d = self.cfg.raw_dir / td / source_id
            d.mkdir(parents=True, exist_ok=True)
            p = d / f"{now().strftime('%H%M%S_%f')[:13]}.json"
            p.write_text(text, encoding="utf-8")
        except OSError:
            pass

    def breaker_state(self) -> dict:
        return {
            sid: {"failures": b.failures, "open": b.is_open, "last_error": b.last_error}
            for sid, b in self._breakers.items()
        }

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._breakers.clear()
            self.stats.clear()


_CLIENT: HttpClient | None = None


def get_client(cfg: Config | None = None) -> HttpClient:
    global _CLIENT
    if _CLIENT is None or (cfg is not None and _CLIENT.cfg is not cfg):
        _CLIENT = HttpClient(cfg)
    return _CLIENT


def reset_client(cfg: Config | None = None) -> HttpClient:
    global _CLIENT
    _CLIENT = HttpClient(cfg)
    return _CLIENT
