# -*- coding: utf-8 -*-
"""按域名的令牌桶 + robots.txt 检查 + 失败熔断（t28）。

三个东西解决三类事故：
  * **令牌桶**：同一域名默认 1 次 / 2 秒（可配），防止把人家站点打挂，也防止自己被封；
  * **robots.txt**：按 UA 判定路径是否允许，结果缓存 24h（不每次抓都去读一遍 robots）；
  * **熔断**：同一域名连续 5 次 5xx/403 → 冷却 10 分钟，期间直接返回「冷却中」不发请求。

状态全在进程内存（单机爬虫够用）；跨进程共享需要 Redis，见 docs/crawl-layer.md 的演进路径。
"""

from __future__ import annotations

import threading
import time
import urllib.parse
import urllib.robotparser
from dataclasses import dataclass, field
from typing import Any, Mapping

DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


# --------------------------------------------------------------------------- 令牌桶


class DomainBucket:
    """每域名一个令牌桶：容量 1，按 interval 补充（等价于「最小间隔」限速）。"""

    def __init__(self, interval: float = 2.0, jitter: float = 0.0):
        self.interval = max(0.0, float(interval))
        self.jitter = max(0.0, float(jitter))
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> float:
        """阻塞到可以发下一次请求，返回实际等待秒数。"""
        with self._lock:
            now = time.monotonic()
            if self._next > now:
                delay = self._next - now
            else:
                delay = 0.0
            span = self.interval + (self.jitter * (0.5 - (time.monotonic() % 1)) if self.jitter else 0.0)
            self._next = max(now, self._next) + max(0.0, span)
        if delay > 0:
            time.sleep(delay)
        return round(delay, 3)


# --------------------------------------------------------------------------- robots


@dataclass
class RobotsVerdict:
    allowed: bool
    reason: str
    crawl_delay: float | None = None


class RobotsCache:
    """robots.txt 读取与缓存（默认 24h）。拿不到 robots 时按「允许」处理并记原因。"""

    def __init__(self, ttl_sec: float = 86400.0, ua: str = DEFAULT_UA, timeout: float = 8.0):
        self.ttl = float(ttl_sec)
        self.ua = ua
        self.timeout = timeout
        self._cache: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None, str]] = {}
        self._lock = threading.Lock()

    def check(self, url: str) -> RobotsVerdict:
        parts = urllib.parse.urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        rp, note = self._get(origin)
        if rp is None:
            return RobotsVerdict(True, note or "robots 不可读，按允许处理")
        try:
            ok = rp.can_fetch(self.ua, url)
        except Exception as e:  # noqa: BLE001
            return RobotsVerdict(True, f"robots 解析异常（{type(e).__name__}），按允许处理")
        delay = None
        try:
            cd = rp.crawl_delay(self.ua)
            delay = float(cd) if cd else None
        except Exception:  # noqa: BLE001
            delay = None
        return RobotsVerdict(ok, "robots 允许" if ok else "robots 禁止该路径", delay)

    def _get(self, origin: str) -> tuple[urllib.robotparser.RobotFileParser | None, str]:
        with self._lock:
            hit = self._cache.get(origin)
            if hit and (time.time() - hit[0]) < self.ttl:
                return hit[1], hit[2]
        rp: urllib.robotparser.RobotFileParser | None = None
        note = ""
        try:
            import requests

            r = requests.get(origin + "/robots.txt", timeout=self.timeout,
                             headers={"User-Agent": self.ua})
            if r.status_code == 200:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse((r.text or "").splitlines())
                note = "robots 已解析"
            elif r.status_code in (401, 403):
                rp = urllib.robotparser.RobotFileParser()
                rp.disallow_all = True
                note = f"robots {r.status_code}，按禁止处理"
            else:
                note = f"robots {r.status_code}，无可读规则"
        except Exception as e:  # noqa: BLE001
            note = f"robots 获取失败（{type(e).__name__}），按允许处理"
        with self._lock:
            self._cache[origin] = (time.time(), rp, note)
        return rp, note


# --------------------------------------------------------------------------- 熔断


@dataclass
class BreakerState:
    fails: int = 0
    open_until: float = 0.0
    last_error: str = ""


class DomainBreaker:
    """连续 N 次 5xx/403 → 该域名冷却 M 秒，期间短路。"""

    def __init__(self, threshold: int = 5, cooldown_sec: float = 600.0):
        self.threshold = max(1, int(threshold))
        self.cooldown = float(cooldown_sec)
        self._state: dict[str, BreakerState] = {}
        self._lock = threading.Lock()

    def is_open(self, domain: str) -> tuple[bool, str]:
        with self._lock:
            st = self._state.get(domain)
            if not st or st.open_until <= time.time():
                return False, ""
            left = int(st.open_until - time.time())
            return True, f"熔断冷却中（剩 {left}s，最后一次错误：{st.last_error or '—'}）"

    def record(self, domain: str, ok: bool, status: int | None = None, error: str = "") -> None:
        with self._lock:
            st = self._state.setdefault(domain, BreakerState())
            hard_fail = (not ok) and (status is None or status >= 500 or status == 403)
            if hard_fail:
                st.fails += 1
                st.last_error = error or f"status={status}"
                if st.fails >= self.threshold:
                    st.open_until = time.time() + self.cooldown
            else:
                st.fails = 0

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            return {k: {"fails": v.fails,
                        "open": v.open_until > now,
                        "left": max(0, int(v.open_until - now)),
                        "last_error": v.last_error}
                    for k, v in self._state.items()}


# --------------------------------------------------------------------------- 门面


@dataclass
class Throttle:
    """域名 → 限速/robots/熔断 的统一入口。"""

    buckets: dict[str, DomainBucket] = field(default_factory=dict)
    robots: RobotsCache = field(default_factory=RobotsCache)
    breaker: DomainBreaker = field(default_factory=DomainBreaker)
    default_interval: float = 2.0
    respect_robots: bool = True
    per_domain_interval: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_config(cls, cfg: Mapping[str, Any] | None) -> "Throttle":
        c = dict(cfg or {})
        ua = str(c.get("user_agent") or DEFAULT_UA)
        return cls(
            robots=RobotsCache(ttl_sec=float(c.get("robots_ttl_sec") or 86400), ua=ua),
            breaker=DomainBreaker(threshold=int(c.get("breaker_threshold") or 5),
                                  cooldown_sec=float(c.get("breaker_cooldown_sec") or 600)),
            default_interval=float(c.get("default_interval_sec") or 2.0),
            respect_robots=bool(c.get("respect_robots", True)),
            per_domain_interval={str(k): float(v) for k, v in (c.get("per_domain_interval") or {}).items()},
        )

    def apply_intervals(self, intervals: Mapping[str, Any] | None) -> None:
        """合并逐域名间隔（target 级配置优先于全局默认）。"""
        for k, v in dict(intervals or {}).items():
            try:
                self.per_domain_interval[str(k)] = float(v)
            except (TypeError, ValueError):
                continue
            bucket = self.buckets.get(str(k))
            if bucket is not None:
                bucket.interval = float(v)

    def gate(self, url: str) -> tuple[bool, str, float]:
        """放行判定 + 等待。返回 (是否放行, 原因, 等待秒数)。"""
        domain = urllib.parse.urlsplit(url).netloc.lower()
        opened, why = self.breaker.is_open(domain)
        if opened:
            return False, why, 0.0
        if self.respect_robots:
            v = self.robots.check(url)
            if not v.allowed:
                return False, v.reason, 0.0
            delay = v.crawl_delay or 0.0
        else:
            delay = 0.0
        interval = self.per_domain_interval.get(domain, self.default_interval)
        if delay and delay > interval:
            interval = delay
        bucket = self.buckets.get(domain)
        if bucket is None:
            bucket = self.buckets[domain] = DomainBucket(interval=interval)
        else:
            bucket.interval = interval
        waited = bucket.wait()
        return True, f"限速 {interval:.1f}s/次", waited

    def report(self, url: str, ok: bool, status: int | None = None, error: str = "") -> None:
        self.breaker.record(urllib.parse.urlsplit(url).netloc.lower(), ok, status, error)

    def snapshot(self) -> dict[str, Any]:
        return {
            "buckets": {k: round(v.interval, 2) for k, v in self.buckets.items()},
            "breaker": self.breaker.snapshot(),
            "respect_robots": self.respect_robots,
        }
