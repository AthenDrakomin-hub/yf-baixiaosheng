"""通用工具：时区 / 防御式取值 / 单位换算 / 契约信封构造。

设计原则（贯穿全包）：
  * **绝不为缺失字段抛异常**。所有取值走 dg()/num()/to_int()，缺字段一律 None。
  * **null ≠ 0**。源里 "-"、""、"null"、缺失键、NaN 全部映射成 None，不映射成 0。
  * **比率一律百分数**（12.34 表示 12.34%），与 data-contract.md §0.1 一致。
  * 时区固定 +08:00（不依赖 tzdata，Windows 上 zoneinfo 未必有 IANA 库）。
"""

from __future__ import annotations

import hashlib
import html as _html
import math
import re
import unicodedata
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any, Iterable, Mapping, Sequence

# --------------------------------------------------------------------------- 时区 / 时间

TZ = timezone(timedelta(hours=8), "Asia/Shanghai")
TZ_NAME = "Asia/Shanghai"

_NULL_TOKENS = {"", "-", "--", "---", "null", "none", "n/a", "na", "nan", "[]", "{}"}


def now() -> datetime:
    return datetime.now(TZ)


def iso(dt: datetime | None = None) -> str:
    """ISO 8601 带时区，秒级精度：2026-12-10T10:03:12+08:00。"""
    dt = dt or now()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt.astimezone(TZ).isoformat(timespec="seconds")


def iso_now() -> str:
    return iso(now())


def epoch_to_iso(v: Any) -> str | None:
    """秒级 epoch → ISO。东财 f124 就是这种。"""
    n = num(v)
    if n is None or n <= 0:
        return None
    try:
        return iso(datetime.fromtimestamp(n, TZ))
    except (OverflowError, OSError, ValueError):
        return None


_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%Y%m%d%H%M%S",
    "%Y%m%d",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%a %b %d %H:%M:%S %z %Y",  # Thu Dec 10 03:28:36 +0800 2026
)


def parse_dt(v: Any) -> datetime | None:
    """把各种时间表示解析成带 +08:00 的 datetime；失败返回 None。"""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=TZ)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        n = float(v)
        if n > 1e11:  # 毫秒
            n /= 1000.0
        if n <= 0:
            return None
        try:
            return datetime.fromtimestamp(n, TZ)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(v).strip()
    if not s or s.lower() in _NULL_TOKENS:
        return None
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=TZ)
        except ValueError:
            continue
    # 兜底：截出 19 位
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        y, mo, d, hh, mm, ss = (int(x) if x else 0 for x in m.groups())
        try:
            return datetime(y, mo, d, hh, mm, ss, tzinfo=TZ)
        except ValueError:
            return None
    m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        try:
            return datetime(y, mo, d, tzinfo=TZ)
        except ValueError:
            return None
    return None


def parse_dt_iso(v: Any) -> str | None:
    dt = parse_dt(v)
    return iso(dt) if dt else None


def trade_date_of(v: Any, default: str | None = None) -> str | None:
    """取日期部分 YYYY-MM-DD。"""
    dt = parse_dt(v)
    if dt:
        return dt.strftime("%Y-%m-%d")
    s = str(v or "").strip()
    return s[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", s) else default


# 交易日历：只做「周末 + 显式节假日表」判定。A 股节假日需每年维护，
# 落到 config/sources.yaml 的 calendar.holidays；未维护时退化为「非周末即交易日」。
_WEEKEND = (5, 6)


def is_trading_day(d: date | None = None, holidays: Iterable[str] | None = None) -> bool:
    d = d or now().date()
    if d.weekday() in _WEEKEND:
        return False
    hs = set(holidays or ())
    return d.strftime("%Y-%m-%d") not in hs


def prev_trading_day(d: date | None = None, holidays: Iterable[str] | None = None) -> date:
    d = d or now().date()
    for _ in range(30):
        d = d - timedelta(days=1)
        if is_trading_day(d, holidays):
            return d
    return d


def current_trade_date(
    at: datetime | None = None,
    holidays: Iterable[str] | None = None,
    open_at: str = "09:15",
    close_at: str = "15:30",
) -> str:
    """此刻归属的交易日。

    盘前（早于 open_at）算上一交易日，因为当天的行情还没开始产生；
    盘后仍算当天（当天的收盘数据有效）。
    """
    at = at or now()
    hh, mm = (int(x) for x in open_at.split(":"))
    if at.weekday() in _WEEKEND or not is_trading_day(at.date(), holidays):
        return prev_trading_day(at.date(), holidays).strftime("%Y-%m-%d")
    if at.time() < dtime(hh, mm):
        return prev_trading_day(at.date(), holidays).strftime("%Y-%m-%d")
    return at.strftime("%Y-%m-%d")


def in_trading_session(at: datetime | None = None, windows: Sequence[tuple[str, str]] | None = None) -> bool:
    """是否在交易时段内（默认 A 股 09:30-11:30 / 13:00-15:00）。用于 stale 判定与延迟探测。"""
    at = at or now()
    windows = windows or (("09:30", "11:30"), ("13:00", "15:00"))
    if not is_trading_day(at.date()):
        return False
    t = at.time()
    for a, b in windows:
        ha, ma = (int(x) for x in a.split(":"))
        hb, mb = (int(x) for x in b.split(":"))
        if dtime(ha, ma) <= t <= dtime(hb, mb):
            return True
    return False


def midnight_epoch_diff_sec(a: str | None, b: str | None) -> float | None:
    """两个 ISO 时间的差（秒，a-b）；任一缺失返回 None。用于延迟度量。"""
    da, db = parse_dt(a), parse_dt(b)
    if not da or not db:
        return None
    return round((da - db).total_seconds(), 3)


# --------------------------------------------------------------------------- 防御式取值


def dg(obj: Any, *path: Any, default: Any = None) -> Any:
    """安全深取值：dg(data, "diff", 0, "f2")，任何一段缺失/类型不符都返回 default。"""
    cur = obj
    for key in path:
        if isinstance(cur, Mapping):
            if key not in cur:
                return default
            cur = cur[key]
        elif isinstance(cur, (list, tuple)):
            if not isinstance(key, int) or not (-len(cur) <= key < len(cur)):
                return default
            cur = cur[key]
        else:
            return default
        if cur is None:
            return default
    return cur


def num(v: Any, scale: float = 1.0, ndigits: int | None = None) -> float | None:
    """转 float。'-'/''/None/NaN → None（**不是 0**）。scale 用于单位换算（如 ÷1000）。"""
    if v is None or isinstance(v, bool):
        return None if v is None else float(v)
    if isinstance(v, (int, float)):
        x = float(v)
        if math.isnan(x) or math.isinf(x):
            return None
    else:
        s = str(v).strip().replace(",", "").replace("，", "")
        if s.lower() in _NULL_TOKENS:
            return None
        try:
            x = float(s)
        except ValueError:
            m = re.search(r"-?\d+(?:\.\d+)?", s)
            if not m:
                return None
            x = float(m.group(0))
        if math.isnan(x) or math.isinf(x):
            return None
    x *= scale
    return round(x, ndigits) if ndigits is not None else x


def to_int(v: Any, scale: float = 1.0) -> int | None:
    x = num(v, scale)
    return None if x is None else int(round(x))


def pct(v: Any, scale: float = 1.0, ndigits: int = 2) -> float | None:
    """比率字段统一保留 2 位小数（百分数口径）。"""
    return num(v, scale, ndigits)


def first_num(*vals: Any, scale: float = 1.0, ndigits: int | None = None) -> float | None:
    for v in vals:
        x = num(v, scale, ndigits)
        if x is not None:
            return x
    return None


def as_list(v: Any) -> list:
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, (tuple, set)):
        return list(v)
    return [v]


def truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return False
    if isinstance(v, (int, float)):
        return v != 0
    return str(v).strip().lower() in {"1", "true", "yes", "y", "on", "是"}


# --------------------------------------------------------------------------- 文本

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[\s\u3000]+")


def strip_html(s: Any) -> str:
    if s is None:
        return ""
    t = str(s)
    t = _TAG_RE.sub(" ", t)
    t = _html.unescape(t)
    t = t.replace("\u200b", "").replace("\ufeff", "")
    return _WS_RE.sub(" ", t).strip()


def norm_ws(s: Any) -> str:
    return _WS_RE.sub(" ", str(s or "")).strip()


def norm_for_dedupe(s: str) -> str:
    t = unicodedata.normalize("NFKC", strip_html(s)).lower()
    t = re.sub(r"[^\w\u4e00-\u9fff]+", "", t)
    return t


def dedupe_key(title: str, body: str = "", length: int = 40) -> str:
    """快讯去重键：标题+正文归一化后的前 N 字（跨源同文只保留一条）。"""
    base = norm_for_dedupe(f"{title}{body}")
    if not base:
        return hashlib.md5(b"empty").hexdigest()
    # 正文常带「财联社12月10日电，」这类前缀，去掉前 12 字再做二次键
    core = base[:length]
    return hashlib.md5(core.encode("utf-8")).hexdigest()[:16]


def short_hash(s: str, n: int = 8) -> str:
    return hashlib.md5(str(s).encode("utf-8")).hexdigest()[:n]


# --------------------------------------------------------------------------- 证券标识


def market_of_code(code: Any, f13: Any = None) -> str:
    """A 股 market 判定：f13（1=沪，0=深/北）优先，代码前缀兜底。"""
    c = str(code or "").strip()
    m = str(f13).strip() if f13 is not None else ""
    if c.startswith(("4", "8", "92")):
        return "BJ"
    if m == "1":
        return "SH"
    if m == "0":
        return "SZ"
    if c.startswith("6"):
        return "SH"
    if c.startswith(("0", "3")):
        return "SZ"
    return "SZ"


def secid_of(code: Any, market: str | None = None) -> str | None:
    c = str(code or "").strip()
    if not c:
        return None
    if market == "HK" or (len(c) == 5 and c.isdigit()):
        return f"116.{c.zfill(5)}"
    mk = market or market_of_code(c)
    return f"{'1' if mk == 'SH' else '0'}.{c}"


def board_of(code: Any, name: Any = None) -> str:
    c = str(code or "").strip()
    n = str(name or "").upper()
    if "ST" in n:
        return "st"
    if c.startswith("688") or c.startswith("689"):
        return "star"
    if c.startswith("30"):
        return "gem"
    if c.startswith(("4", "8", "92")):
        return "bse"
    return "main"


def limit_ratio(code: Any = None, name: Any = None) -> float:
    """涨跌停比例（契约 §1 派生规则）：ST 5%、创业/科创 20%、北交所 30%、其余 10%。"""
    b = board_of(code, name)
    if b == "st":
        return 0.05
    if b in ("gem", "star"):
        return 0.20
    if b == "bse":
        return 0.30
    return 0.10


def limit_prices(prev_close: Any, code: Any = None, name: Any = None) -> tuple[float | None, float | None]:
    pc = num(prev_close)
    if pc is None or pc <= 0:
        return None, None
    r = limit_ratio(code, name)
    return round(pc * (1 + r), 2), round(pc * (1 - r), 2)


def is_at_limit(price: Any, limit_price: Any, tol: float = 0.005) -> bool:
    p, lp = num(price), num(limit_price)
    if p is None or lp is None or lp <= 0:
        return False
    return abs(p - lp) <= tol


def parse_hhmmss(v: Any) -> str | None:
    """东财 fbt/lbt 是 HHMMSS 整数（92500 → 09:25:00）。必须先补零到 6 位再切片。"""
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s or s.lower() in _NULL_TOKENS:
            return None
        if ":" in s:
            parts = s.split(":")
            if len(parts) == 2:
                parts.append("00")
            try:
                hh, mm, ss = (int(p) for p in parts[:3])
            except ValueError:
                return None
            if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59):
                return None
            return f"{hh:02d}:{mm:02d}:{ss:02d}"
        if not s.isdigit():
            return None
        v = int(s)
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    s = f"{n:06d}"
    hh, mm, ss = s[0:2], s[2:4], s[4:6]
    try:
        if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59 and 0 <= int(ss) <= 59):
            return None
    except ValueError:
        return None
    return f"{hh}:{mm}:{ss}"


# --------------------------------------------------------------------------- 契约信封

DATETIME_FIELDS_HINT = ("ts", "data_as_of", "produced_at", "event_time", "ingest_time")


def make_batch_id(zone: str, entity: str, seq: int = 1, at: datetime | None = None) -> str:
    at = at or now()
    return f"{at.strftime('%Y%m%d')}-{at.strftime('%H%M%S')}-{zone}-{entity}-{int(seq):02d}"


def envelope(
    *,
    entity: str,
    zone: str,
    trade_date: str,
    records: list,
    source: Mapping[str, Any] | None = None,
    data_as_of: str | None = None,
    produced_at: str | None = None,
    stale: bool = False,
    seq: int = 1,
    extra: Mapping[str, Any] | None = None,
) -> dict:
    """按 data-contract.md §0.2 构造统一信封。"""
    src = {
        "name": (source or {}).get("name") or "unknown",
        "endpoint": (source or {}).get("endpoint") or "",
        "fallback_used": bool((source or {}).get("fallback_used", False)),
        "http_status": (source or {}).get("http_status"),
        "latency_ms": (source or {}).get("latency_ms"),
    }
    env = {
        "schema_version": "1.0.0",
        "entity": entity,
        "zone": zone,
        "trade_date": trade_date,
        "batch_id": make_batch_id(zone, entity, seq),
        "data_as_of": data_as_of or iso_now(),
        "produced_at": produced_at or iso_now(),
        "stale": bool(stale),
        "source": src,
        "count": len(records or []),
        "records": records or [],
    }
    if extra:
        for k, v in extra.items():
            env[k if k.startswith("x_") or k in ("summary", "note") else f"x_{k}"] = v
    return env


def fill_missing_keys(record: Mapping[str, Any], schema_fields: Sequence[str]) -> dict:
    """契约 §0.1：可空字段必须显式传 null，不得省略键（前端按 key 存在性渲染）。"""
    out = dict(record)
    for f in schema_fields:
        out.setdefault(f, None)
    return out


# --------------------------------------------------------------------------- 工具类型（v1.1 前向兼容）

INSTRUMENT_TYPES = ("equity", "index", "fx", "rate")

# 契约 v1.1 草案：指数/外汇/利率类记录这些字段必须给 null（不是 0），且不参与选股打分。
# 0 会被下游当成「真实为 0」参与排序，null 才会被跳过——这是脏数据的来源，解析层就要掐掉。
NON_EQUITY_NULL_FIELDS = (
    "total_mv", "float_mv", "turnover_rate", "vol_ratio", "pe_ttm", "pb",
    "board", "industry", "industry_std", "limit_up_price", "limit_down_price",
    "is_limit_up", "is_limit_down", "seal_ratio", "limit_ratio",
    # 港股口径的同类字段（hk_quote 用 *_hkd 后缀，同样不能给 0）
    "total_mv_hkd", "float_mv_hkd", "hk_board",
)

# value_unit 固定枚举（与 event.metrics[].unit 的枚举是两套，别混用）
VALUE_UNITS = ("cny_share", "hkd_share", "usd_share", "index_pt", "cny_per_unit", "pct")


def apply_instrument_type(record: dict, instrument_type: str, *, value_unit: str | None = None) -> dict:
    """给记录打上 instrument_type / value_unit / x_scoreable，并把非股票类的估值字段清成 null。

    `x_scoreable=false` 是给引擎层的硬开关：t5 选股打分只吃 equity，指数/汇率只做背景。
    """
    it = instrument_type if instrument_type in INSTRUMENT_TYPES else "equity"
    record["instrument_type"] = it
    record["value_unit"] = value_unit or ("index_pt" if it == "index" else ("pct" if it == "rate" else ("cny_per_unit" if it == "fx" else "cny_share")))
    record["x_scoreable"] = it == "equity"
    if it != "equity":
        for f in NON_EQUITY_NULL_FIELDS:
            if f in record:
                record[f] = None
    return record


def missing_fields(records: Iterable[Mapping[str, Any]], required: Sequence[str], sample: int = 5) -> list[str]:
    """返回前 sample 条记录里缺失（键不存在或值为 None）的必需字段名。"""
    miss: list[str] = []
    for i, r in enumerate(records):
        if i >= sample:
            break
        if not isinstance(r, Mapping):
            continue
        for f in required:
            if f not in r or r.get(f) is None:
                if f not in miss:
                    miss.append(f)
    return miss


def round_floats(obj: Any, ndigits: int = 6) -> Any:
    """JSON 落盘前压缩浮点尾巴（东财大量 5846929611.5199999 这种）。"""
    if isinstance(obj, float):
        return round(obj, ndigits)
    if isinstance(obj, dict):
        return {k: round_floats(v, ndigits) for k, v in obj.items()}
    if isinstance(obj, list):
        return [round_floats(v, ndigits) for v in obj]
    return obj
