"""磁盘缓存 + 离线 fixture。

三层落盘（按 data-contract.md §10.5 的存储分层精神，命名按「交易日 + 数据种类」）：

    data/cache/{trade_date}/{kind}.json         当日缓存（带 ttl_sec，命中即用）
    data/cache/last_good/{kind}.json            最近一次成功结果（不限日期，供降级）
    data/fixtures/{kind}.json                   离线基线快照（真实抓取一次，含抓取时间）

缓存信封（不是契约信封，是缓存包装）：
    {"kind", "trade_date", "cached_at", "expires_at", "ttl_sec",
     "source_id", "envelope": {...契约信封...}}

写盘一律「临时文件 + os.replace」，避免并发读到半个文件。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Iterable

from .config import Config, get_config
from .util import dg, iso_now, now, parse_dt, round_floats

__all__ = ["DiskCache", "get_cache", "CacheHit"]


class CacheHit:
    """一次缓存命中。"""

    __slots__ = ("envelope", "age_sec", "ttl_sec", "kind", "path", "origin")

    def __init__(self, *, envelope: dict, age_sec: float, ttl_sec: int | None, kind: str, path: Path, origin: str):
        self.envelope = envelope
        self.age_sec = age_sec
        self.ttl_sec = ttl_sec
        self.kind = kind
        self.path = path
        self.origin = origin  # 'cache' | 'last_good' | 'fixture'

    @property
    def expired(self) -> bool:
        return self.ttl_sec is not None and self.age_sec > float(self.ttl_sec)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<CacheHit {self.kind} origin={self.origin} age={self.age_sec:.0f}s expired={self.expired}>"


def _write_json_atomic(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    payload = json.dumps(round_floats(data), ensure_ascii=False, separators=(",", ":"))
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, path)
    return path


def _read_json(path: Path, max_bytes: int = 64 * 1024 * 1024) -> Any:
    if not path.exists() or not path.is_file():
        return None
    try:
        if path.stat().st_size > max_bytes:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None


class DiskCache:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or get_config()

    # -- 路径 ---------------------------------------------------------------
    def _kind_name(self, kind: str) -> str:
        return str(kind).replace(".", "__").replace("/", "_")

    def cache_path(self, kind: str, trade_date: str) -> Path:
        return self.cfg.cache_dir / str(trade_date) / f"{self._kind_name(kind)}.json"

    def last_good_path(self, kind: str) -> Path:
        return self.cfg.cache_dir / "last_good" / f"{self._kind_name(kind)}.json"

    def fixture_path(self, kind: str) -> Path:
        return self.cfg.fixtures_dir / f"{self._kind_name(kind)}.json"

    # -- 写 -----------------------------------------------------------------
    def put(self, kind: str, envelope: dict, *, source_id: str | None = None, ttl_sec: int | None = None) -> dict:
        """写入当日缓存 + last_good。返回写入元信息。"""
        if not self.cfg.get("cache.enabled", True):
            return {"written": False, "reason": "cache disabled"}
        trade_date = str(dg(envelope, "trade_date", default="unknown") or "unknown")
        ttl = int(ttl_sec if ttl_sec is not None else self.cfg.ttl(kind))
        t0 = time.time()
        wrapper = {
            "kind": kind,
            "trade_date": trade_date,
            "cached_at": iso_now(),
            "cached_epoch": t0,
            "expires_at": t0 + ttl,
            "ttl_sec": ttl,
            "source_id": source_id or dg(envelope, "source", "name", default="unknown"),
            "envelope": envelope,
        }
        p1 = _write_json_atomic(self.cache_path(kind, trade_date), wrapper)
        p2 = _write_json_atomic(self.last_good_path(kind), wrapper)
        return {"written": True, "path": str(p1), "last_good": str(p2), "ttl_sec": ttl}

    def save_fixture(self, kind: str, envelope: dict, *, note: str | None = None) -> Path:
        """把一次真实抓取存成离线基线（含抓取时间戳，t5/t7 靠它离线跑通）。"""
        meta = {
            "kind": kind,
            "captured_at": iso_now(),
            "captured_epoch": time.time(),
            "note": note or "real capture, used as offline baseline",
            "source": dg(envelope, "source", default={}),
            "count": dg(envelope, "count", default=0),
        }
        p = _write_json_atomic(self.fixture_path(kind), {"fixture_meta": meta, "envelope": envelope})
        return p

    # -- 读 -----------------------------------------------------------------
    def _load_wrapper(self, path: Path, kind: str, origin: str) -> CacheHit | None:
        data = _read_json(path)
        if not isinstance(data, dict):
            return None
        env = data.get("envelope")
        if not isinstance(env, dict):
            return None
        cached_epoch = data.get("cached_epoch")
        if not isinstance(cached_epoch, (int, float)):
            cached_epoch = time.time()
        age = max(0.0, time.time() - float(cached_epoch))
        ttl = data.get("ttl_sec")
        return CacheHit(
            envelope=env,
            age_sec=age,
            ttl_sec=int(ttl) if isinstance(ttl, (int, float)) else None,
            kind=kind,
            path=path,
            origin=origin,
        )

    def get(self, kind: str, *, trade_date: str | None = None, ttl_sec: int | None = None, allow_expired: bool = False) -> CacheHit | None:
        """读当日缓存；未过期才返回（allow_expired=True 时过期也返回，由调用方标 stale）。"""
        td = trade_date or self._guess_trade_date(kind)
        hit = self._load_wrapper(self.cache_path(kind, td), kind, "cache") if td else None
        if hit is None:
            return None
        if ttl_sec is not None:
            hit.ttl_sec = int(ttl_sec)
        if hit.expired and not allow_expired:
            return None
        return hit

    def last_good(self, kind: str) -> CacheHit | None:
        """最近一次成功结果，用于源失败时的降级（调用方负责标 stale=True）。"""
        return self._load_wrapper(self.last_good_path(kind), kind, "last_good")

    def load_fixture(self, kind: str) -> CacheHit | None:
        path = self.fixture_path(kind)
        data = _read_json(path)
        if not isinstance(data, dict):
            return None
        env = data.get("envelope")
        if not isinstance(env, dict):
            # 兼容直接存信封的旧格式
            if dg(data, "entity") and dg(data, "records") is not None:
                env = data
            else:
                return None
        me = data.get("fixture_meta") or {}
        cap = me.get("captured_at") or dg(env, "produced_at") or iso_now()
        dt = parse_dt(cap)
        age = (now() - dt).total_seconds() if dt else 0.0
        return CacheHit(
            envelope=env,
            age_sec=max(0.0, age),
            ttl_sec=None,
            kind=kind,
            path=path,
            origin="fixture",
        )

    def has_fixture(self, kind: str) -> bool:
        return self.fixture_path(kind).is_file()

    def list_fixtures(self) -> list[dict]:
        d = self.cfg.fixtures_dir
        if not d.is_dir():
            return []
        out = []
        for p in sorted(d.glob("*.json")):
            data = _read_json(p) or {}
            me = data.get("fixture_meta") or {}
            out.append(
                {
                    "kind": p.stem,
                    "path": str(p),
                    "size": p.stat().st_size,
                    "captured_at": me.get("captured_at"),
                    "count": dg(data, "envelope", "count"),
                }
            )
        return out

    def purge(self, *, keep_days: int = 7) -> int:
        """清掉过期日期的缓存目录（默认保留 7 天）。返回删除的文件数。"""
        d = self.cfg.cache_dir
        if not d.is_dir():
            return 0
        cutoff = time.time() - keep_days * 86400
        n = 0
        for sub in d.iterdir():
            if not sub.is_dir() or sub.name == "last_good":
                continue
            try:
                if sub.stat().st_mtime < cutoff:
                    for f in sub.glob("*.json"):
                        f.unlink(missing_ok=True)
                        n += 1
                    sub.rmdir()
            except OSError:
                continue
        return n

    # -- 内部 ---------------------------------------------------------------
    def _guess_trade_date(self, kind: str) -> str | None:
        """不知道交易日时，取 last_good 里的 trade_date 兜底。"""
        lg = _read_json(self.last_good_path(kind))
        if isinstance(lg, dict):
            td = lg.get("trade_date")
            if td:
                return str(td)
        return None

    def stats(self) -> dict:
        return {
            "cache_dir": str(self.cfg.cache_dir),
            "fixtures_dir": str(self.cfg.fixtures_dir),
            "fixtures": len(self.list_fixtures()),
            "cache_days": sorted([p.name for p in self.cfg.cache_dir.iterdir() if p.is_dir()]) if self.cfg.cache_dir.is_dir() else [],
        }

    def iter_envelopes(self, kinds: Iterable[str]) -> dict[str, dict]:
        out = {}
        for k in kinds:
            hit = self.load_fixture(k) or self.last_good(k)
            if hit:
                out[k] = hit.envelope
        return out


_CACHE: DiskCache | None = None


def get_cache(cfg: Config | None = None) -> DiskCache:
    global _CACHE
    if _CACHE is None or (cfg is not None and _CACHE.cfg is not cfg):
        _CACHE = DiskCache(cfg)
    return _CACHE
