"""适配器基座：参数模板、分页、主备降级链、契约信封装配。

每个适配器只负责「把一次成功响应解析成 SourceRun」，其余全部交给本模块：

    run_chain(kind=..., entity=..., zone=..., primary=lambda: ..., fallbacks=[...])

降级顺序（与 data-sources.md §10.4 一致）：
    主源 → 备源 → 当日缓存(过期先用) → last_good → 离线 fixture → 空结果+错误标记

「显式抛错」约定：解析器发现「HTTP 200 但业务失败」（如 push2ex 缺 ut 返回 rc=102）
必须 raise CollectorError，不许 return []。否则空数据会被当成真实行情，下游全错。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..cache import get_cache
from ..config import Config, get_config
from ..http import FetchResult, HttpClient, get_client
from ..util import (
    current_trade_date,
    dg,
    envelope as make_envelope,
    iso_now,
    missing_fields,
    now,
)

__all__ = [
    "CollectorError",
    "SourceRun",
    "src_cfg",
    "build_params",
    "apply_filter",
    "list_of",
    "require_rc",
    "fetch_json_source",
    "fetch_pages",
    "run_chain",
    "stale_of",
]


class CollectorError(RuntimeError):
    """业务级失败（HTTP 成功但内容不可用）。必须显式抛出，不得静默当空数据。"""


# --------------------------------------------------------------------------- 源配置


def src_cfg(cfg: Config, source_id: str) -> dict:
    s = cfg.source(source_id)
    if not s:
        raise CollectorError(f"source '{source_id}' not configured in config/sources.yaml")
    if not bool(s.get("enabled", True)):
        reason = s.get("disabled_reason") or "disabled"
        raise CollectorError(f"source '{source_id}' disabled: {reason}")
    return s


def _fmt_value(v: Any, ctx: Mapping[str, Any]) -> Any:
    if isinstance(v, str) and "{" in v:
        try:
            return v.format(**ctx)
        except (KeyError, IndexError, ValueError):
            return v
    return v


def build_params(
    cfg: Config,
    source_id: str,
    *,
    trade_date: str | None = None,
    overrides: Mapping[str, Any] | None = None,
    drop: Iterable[str] = (),
) -> dict:
    """取源配置里的 params，做 {trade_date}/{trade_date_compact}/{query} 模板替换。"""
    s = src_cfg(cfg, source_id)
    ctx = {
        "trade_date": trade_date or current_trade_date(holidays=cfg.holidays),
        "trade_date_compact": re.sub(r"\D", "", trade_date or current_trade_date(holidays=cfg.holidays)),
        "today": now().strftime("%Y-%m-%d"),
        "now": iso_now(),
    }
    params = {k: _fmt_value(v, ctx) for k, v in (s.get("params") or {}).items()}
    for k, v in (overrides or {}).items():
        params[k] = _fmt_value(v, ctx)
    for k in drop:
        params.pop(k, None)
    return params


def apply_filter(cfg: Config, source_id: str, trade_date: str | None = None) -> str | None:
    """datacenter 的 filter 必须显式拼，否则会返回 2015 年的老数据。

    返回值是**预编码**的：引号 → %27、等号 → %3D、括号保持字面量。
    HttpClient 对 `filter` 参数不做二次 urlencode（见 http.RAW_QUERY_KEYS）。
    """
    s = cfg.source(source_id)
    tpl = s.get("filter_template")
    if not tpl:
        return None
    td = trade_date or current_trade_date(holidays=cfg.holidays)
    raw = str(tpl).format(trade_date=td, trade_date_compact=re.sub(r"\D", "", td))
    return raw.replace("'", "%27").replace("=", "%3D")


def list_of(payload: Any, path: Sequence[str] | None) -> list:
    """按路径取列表；路径缺失返回 []（不抛）。"""
    if payload is None:
        return []
    cur = payload
    for seg in path or ():
        if isinstance(cur, Mapping):
            cur = cur.get(seg)
        elif isinstance(cur, (list, tuple)) and str(seg).isdigit():
            idx = int(seg)
            cur = cur[idx] if idx < len(cur) else None
        else:
            return []
        if cur is None:
            return []
    return cur if isinstance(cur, list) else []


def require_rc(payload: Any, source_id: str, *, rc_path: Sequence[str] = ("rc",), ok_values=(0,)) -> None:
    """东财 push2/push2ex：rc != 0 是业务失败，必须抛（典型：缺 ut → rc=102 但 HTTP 200）。"""
    if payload is None:
        raise CollectorError(f"{source_id}: empty payload")
    rc = dg(payload, *rc_path)
    if rc is None:
        return
    try:
        rc_int = int(rc)
    except (TypeError, ValueError):
        return
    if rc_int not in set(ok_values):
        raise CollectorError(f"{source_id}: rc={rc_int}（业务失败，常见于缺 ut/date 参数或非法 secid）")


def require_success(payload: Any, source_id: str) -> None:
    """datacenter：{"success": false, "code": 9201, "message": "返回数据为空"} 必须区分「没有数据」和「参数错」。"""
    if payload is None:
        raise CollectorError(f"{source_id}: empty payload")
    ok = payload.get("success") if isinstance(payload, Mapping) else None
    if ok is False:
        msg = payload.get("message") or "unknown"
        code = payload.get("code")
        if code == 9201 or "为空" in str(msg):
            # 当日无数据（如 T+0 龙虎榜 17:00 前）
            raise CollectorError(f"{source_id}: no data yet ({msg})")
        raise CollectorError(f"{source_id}: success=false code={code} message={msg}")


# --------------------------------------------------------------------------- 单源结果


@dataclass
class SourceRun:
    """一次「成功抓取」的解析结果。失败不构造它，直接抛 CollectorError。"""

    records: list
    source_name: str
    endpoint: str = ""
    http_status: int | None = None
    latency_ms: int | None = None
    data_as_of: str | None = None
    extra: dict = field(default_factory=dict)   # 会写成 x_* 进信封
    notes: list = field(default_factory=list)
    trade_date: str | None = None

    @classmethod
    def of(
        cls,
        records: list,
        source: Mapping[str, Any],
        *,
        data_as_of: str | None = None,
        endpoint: str = "",
        http_status: int | None = None,
        latency_ms: int | None = None,
        extra: Mapping[str, Any] | None = None,
        notes: Sequence[str] | None = None,
        trade_date: str | None = None,
    ) -> "SourceRun":
        return cls(
            records=list(records or []),
            source_name=str(source.get("name") or source.get("id") or "unknown"),
            endpoint=endpoint or str(source.get("endpoint") or ""),
            http_status=http_status,
            latency_ms=latency_ms,
            data_as_of=data_as_of,
            extra=dict(extra or {}),
            notes=list(notes or []),
            trade_date=trade_date,
        )


# --------------------------------------------------------------------------- 抓取帮手


def fetch_json_source(
    cfg: Config,
    client: HttpClient,
    source_id: str,
    *,
    trade_date: str | None = None,
    overrides: Mapping[str, Any] | None = None,
    url: str | None = None,
    with_filter: bool = False,
    extra_params: Mapping[str, Any] | None = None,
) -> FetchResult:
    """按源配置抓一次 JSON（含 filter 拼接与模板替换）。不抛异常，失败返回 ok=False。"""
    s = cfg.source(source_id)
    base = url or s.get("base") or ""
    params = build_params(cfg, source_id, trade_date=trade_date, overrides=overrides)
    if with_filter:
        f = apply_filter(cfg, source_id, trade_date)
        if f:
            params["filter"] = f
    for k, v in (extra_params or {}).items():
        params[k] = v
    enc = s.get("encoding") or None
    timeout = None
    to = s.get("timeout")
    if isinstance(to, Mapping):
        timeout = (float(to.get("connect", 5.0)), float(to.get("read", 15.0)))
    return client.get(base, source_id=source_id, params=params, encoding=enc, expect="json", timeout=timeout)


def fetch_pages(
    cfg: Config,
    client: HttpClient,
    source_id: str,
    *,
    list_path: Sequence[str] = ("data", "diff"),
    total_path: Sequence[str] = ("data", "total"),
    page_param: str = "pn",
    size_param: str = "pz",
    page_size: int | None = None,
    max_pages: int = 0,
    trade_date: str | None = None,
    with_filter: bool = False,
    require_rc_ok: bool = True,
) -> tuple[list, dict]:
    """东财 clist 分页抓取。返回 (items, meta)。第一页就失败则抛 CollectorError。"""
    s = src_cfg(cfg, source_id)
    page_cfg = s.get("page_params") or {}
    page_param = page_cfg.get("page", page_param)
    size_param = page_cfg.get("size", size_param)
    size = int(page_size or (s.get("params") or {}).get(size_param) or 100)
    cap = int(s.get("page_size_max") or 100)
    size = min(size, cap)

    items: list = []
    meta = {"pages": 0, "http_status": None, "latency_ms": None, "source_id": source_id, "total": None}
    total = None
    page = 1
    while True:
        res = fetch_json_source(
            cfg, client, source_id, trade_date=trade_date,
            overrides={page_param: page, size_param: size}, with_filter=with_filter,
        )
        meta["http_status"] = res.http_status
        meta["latency_ms"] = (meta["latency_ms"] or 0) + (res.latency_ms or 0)
        if not res.ok:
            if page == 1:
                raise CollectorError(f"{source_id}: {res.error} (http={res.http_status})")
            break
        if require_rc_ok:
            require_rc(res.json, source_id)
        chunk = list_of(res.json, list_path)
        if total is None:
            total = dg(res.json, *total_path)
            meta["total"] = total
        if not chunk:
            break
        items.extend(chunk)
        meta["pages"] = page
        if max_pages and page >= int(max_pages):
            break
        if isinstance(total, int) and total > 0 and len(items) >= total:
            break
        if len(chunk) < size:
            break
        page += 1
        if page > 400:  # 死循环保护
            break
    if not items:
        raise CollectorError(f"{source_id}: 分页抓取结果为空（total={total}）")
    return items, meta


# --------------------------------------------------------------------------- 降级链


def stale_of(entity: str, cfg: Config, data_as_of: str | None = None, *, session_open: bool | None = None) -> bool:
    """按 data-contract.md §0.3 的时效阈值判定 stale。

    两套判定，避免「盘前拿到上一交易日收盘快照」被误判成 stale：

    * **交易时段内**（09:30-11:30 / 13:00-15:00）：按秒级阈值比 age（quote 5s、涨停池 90s…）；
    * **非交易时段**：只要数据归属的是「最近一个交易日」，就不算 stale——盘前/盘后
      市场本来就不再产生新数据，拿收盘快照是唯一正确答案，不该让整份盘前报告带 stale。
    * `lhb` 是 T+1 数据，按日期比对；`event` 恒定 10 分钟阈值。
    """
    from ..util import current_trade_date, in_trading_session, midnight_epoch_diff_sec, trade_date_of

    if not data_as_of:
        return False
    if session_open is None:
        session_open = in_trading_session()
    data_td = trade_date_of(data_as_of)
    expected_td = current_trade_date(holidays=cfg.holidays)

    if entity == "event":
        age = midnight_epoch_diff_sec(iso_now(), data_as_of)
        return age is not None and age > 600

    if entity == "lhb":
        # 龙虎榜是 T+1：日期对得上就算新鲜（当日 17:00 前取不到当天数据是正常的）
        return bool(data_td and expected_td and data_td != expected_td)

    limits = {
        "quote": 5,
        "limit_up_pool": 90,
        "hk_quote": 10,
        "fund_flow": 300,
    }
    if not session_open:
        return bool(data_td and expected_td and data_td != expected_td)

    age = midnight_epoch_diff_sec(iso_now(), data_as_of)
    if age is None:
        return False
    return age > float(limits.get(entity, 300))


def run_chain(
    *,
    kind: str,
    entity: str,
    zone: str,
    primary: Callable[[], SourceRun] | None,
    fallbacks: Sequence[tuple[str, Callable[[], SourceRun]]] = (),
    cfg: Config | None = None,
    client: HttpClient | None = None,
    trade_date: str | None = None,
    allow_cache: bool = True,
    allow_fixture: bool = True,
    required_fields: Sequence[str] = (),
    seq: int = 1,
) -> dict:
    """执行主备降级链并返回契约信封。**任何情况下都返回信封，不抛异常。**"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    cache = get_cache(cfg)
    td = trade_date or current_trade_date(holidays=cfg.holidays)
    errors: list[str] = []
    steps: list[dict] = []
    started = time.time()

    def _finish(run: SourceRun, *, fallback_used: bool, origin: str | None = None) -> dict:
        data_as_of = run.data_as_of or iso_now()
        extra = dict(run.extra or {})
        extra["x_trace"] = {
            "kind": kind,
            "origin": origin or "primary",
            "errors": errors,
            "steps": steps,
            "elapsed_ms": int((time.time() - started) * 1000),
            "required_missing": missing_fields(run.records, required_fields) if required_fields else [],
            "notes": run.notes,
        }
        env = make_envelope(
            entity=entity,
            zone=zone,
            trade_date=run.trade_date or td,
            records=run.records,
            source={
                "name": run.source_name,
                "endpoint": run.endpoint,
                "fallback_used": fallback_used or bool(origin in ("last_good", "fixture")),
                "http_status": run.http_status,
                "latency_ms": run.latency_ms,
            },
            data_as_of=data_as_of,
            stale=stale_of(entity, cfg, data_as_of) if origin in (None, "primary", "fallback") else True,
            seq=seq,
            extra=extra,
        )
        if not fallback_used and origin in (None, "primary", "fallback"):
            try:
                cache.put(kind, env, source_id=run.source_name)
            except OSError as e:  # 缓存写失败不能影响主链路
                env.setdefault("x_trace", {})["cache_error"] = str(e)[:200]
        return env

    def _try(name: str, thunk: Callable[[], SourceRun], origin: str):
        t0 = time.time()
        try:
            run = thunk()
            if not run.records:
                raise CollectorError(f"{name}: parsed 0 records")
            steps.append({"step": name, "origin": origin, "ok": True, "ms": int((time.time() - t0) * 1000), "count": len(run.records)})
            return run
        except Exception as e:  # noqa: BLE001 - 降级链必须吞掉一切异常
            msg = f"{name}: {type(e).__name__}: {e}"[:400]
            errors.append(msg)
            steps.append({"step": name, "origin": origin, "ok": False, "ms": int((time.time() - t0) * 1000), "error": msg})
            return None

    # 1) 离线模式：直接 fixture / last_good
    if cfg.offline:
        hit = None
        if allow_fixture:
            hit = cache.load_fixture(kind)
        if hit is None and allow_cache:
            hit = cache.last_good(kind)
        if hit is not None:
            env = dict(hit.envelope)
            env["stale"] = True
            env["source"] = {**(env.get("source") or {}), "fallback_used": True}
            env.setdefault("x_trace", {})
            env["x_trace"] = {**env["x_trace"], "kind": kind, "origin": hit.origin, "offline": True,
                              "errors": [], "steps": [], "age_sec": round(hit.age_sec, 1)}
            return env
        return make_envelope(
            entity=entity, zone=zone, trade_date=td, records=[],
            source={"name": f"{kind}@offline", "endpoint": "", "fallback_used": True},
            stale=True, seq=seq,
            extra={"x_trace": {"kind": kind, "origin": "none", "offline": True,
                               "errors": ["offline mode and no fixture/cache available"], "steps": []},
                   "x_note": "offline with no fixture",
                   "x_degraded": True},
        )

    # 2) 主源
    if primary is not None:
        run = _try("primary", primary, "primary")
        if run is not None:
            return _finish(run, fallback_used=False, origin="primary")

    # 3) 备源
    for name, thunk in fallbacks:
        run = _try(name, thunk, "fallback")
        if run is not None:
            return _finish(run, fallback_used=True, origin="fallback")

    # 4) 当日缓存（过期也用，标 stale）
    if allow_cache:
        hit = cache.get(kind, trade_date=td, allow_expired=True)
        if hit is not None:
            env = dict(hit.envelope)
            env["stale"] = True
            env["source"] = {**(env.get("source") or {}), "fallback_used": True}
            env["x_trace"] = {"kind": kind, "origin": "cache", "errors": errors, "steps": steps,
                              "age_sec": round(hit.age_sec, 1), "expired": hit.expired}
            return env

    # 5) last_good / 6) fixture
    for origin in ("last_good", "fixture"):
        if origin == "fixture" and not allow_fixture:
            continue
        hit = cache.last_good(kind) if origin == "last_good" else cache.load_fixture(kind)
        if hit is None:
            continue
        env = dict(hit.envelope)
        env["stale"] = True
        env["source"] = {**(env.get("source") or {}), "fallback_used": True}
        env["x_trace"] = {"kind": kind, "origin": origin, "errors": errors, "steps": steps,
                          "age_sec": round(hit.age_sec, 1)}
        return env

    # 7) 全部失败：空信封 + 明确标记（不抛，也不伪装成空行情）
    return make_envelope(
        entity=entity, zone=zone, trade_date=td, records=[],
        source={"name": f"{kind}@unavailable", "endpoint": "", "fallback_used": True},
        stale=True, seq=seq,
        extra={"x_trace": {"kind": kind, "origin": "none", "errors": errors, "steps": steps},
               "x_note": "all sources failed",
               "x_degraded": True},
    )
