"""适配器注册表与统一调度。

    from yf import collect
    env = collect("limit_up_pool")            # 返回契约信封
    env = collect("event_ai", include_web=False)

REGISTRY 是「有哪些数据种类」的唯一事实来源：collect_check / probe / t5 引擎都从这里取清单。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..config import Config, get_config
from ..http import HttpClient, get_client

from . import a_share, events, hk, news, series

__all__ = ["REGISTRY", "KindSpec", "collect", "collect_all", "list_kinds"]


@dataclass(frozen=True)
class KindSpec:
    kind: str
    label: str
    entity: str
    zone: str
    cfg_path: str          # collectors.<cfg_path>.enabled 开关
    fn: Callable[..., dict]
    required: tuple[str, ...] = ()
    note: str = ""


REGISTRY: dict[str, KindSpec] = {
    # ---------------- A 股 ----------------
    "quote": KindSpec(
        kind="quote", label="A股全市场行情快照", entity="quote", zone="a_share",
        cfg_path="a_share.quote", fn=a_share.fetch_quotes,
        required=("code", "market", "price", "prev_close", "change_pct", "volume", "amount", "turnover_rate"),
        note="clist pz 上限 100；备源新浪行情中心（全市场）",
    ),
    "limit_up_pool": KindSpec(
        kind="limit_up_pool", label="涨停池（含炸板/量比补齐）", entity="limit_up_pool", zone="a_share",
        cfg_path="a_share.limit_up_pool", fn=a_share.fetch_limit_up_pool,
        required=("code", "name", "price", "change_pct", "first_seal_time", "seal_amount",
                  "consecutive_days", "turnover_rate", "vol_ratio"),
        note="ut+date 必带；缺参 rc=102",
    ),
    "sector_flow": KindSpec(
        kind="sector_flow", label="板块主力净额与涨幅", entity="fund_flow", zone="money_flow",
        cfg_path="a_share.sector_flow", fn=a_share.fetch_sector_flow,
        required=("flow_type", "scope", "scope_id", "scope_name", "net_amount"),
        note="备源新浪板块资金流（带买卖分项）",
    ),
    "stock_flow": KindSpec(
        kind="stock_flow", label="个股主力净额排行", entity="fund_flow", zone="money_flow",
        cfg_path="a_share.stock_flow", fn=a_share.fetch_stock_flow,
        required=("flow_type", "scope", "scope_id", "net_amount"),
        note="无同等级备源",
    ),
    "lhb": KindSpec(
        kind="lhb", label="龙虎榜（榜单+营业部明细）", entity="lhb", zone="a_share",
        cfg_path="a_share.lhb", fn=a_share.fetch_lhb,
        required=("code", "name", "net_buy", "seats"),
        note="filter 必带；席位明细走 DAILYDETAILSBUY/SELL",
    ),
    "margin": KindSpec(
        kind="margin", label="两融（人工 CSV 兜底）", entity="fund_flow", zone="money_flow",
        cfg_path="a_share.margin", fn=a_share.fetch_margin,
        required=("flow_type", "margin_balance"),
        note="默认关闭：无可靠接口源",
    ),
    # ---------------- 港股 ----------------
    "hk_quote": KindSpec(
        kind="hk_quote", label="港股指数+热门标的+A-H溢价", entity="hk_quote", zone="hk_stock",
        cfg_path="hk.hk_quote", fn=hk.fetch_hk_quotes,
        required=("code", "name", "price_hkd", "prev_close_hkd", "change_pct"),
        note="价格按 f59 还原；恒科缺失记 data_gap",
    ),
    "southbound": KindSpec(
        kind="southbound", label="南向/北向资金（北向 null）", entity="fund_flow", zone="money_flow",
        cfg_path="hk.southbound", fn=hk.fetch_southbound,
        required=("flow_type", "scope", "scope_id"),
        note="南向语义疑为额度使用量，打 x_semantics 待复测",
    ),
    # ---------------- 跨市场指数 ----------------
    "index_global": KindSpec(
        kind="index_global", label="全球指数/美元指数/SOXX代理/美债10Y", entity="quote", zone="trump",
        cfg_path="cross.index_global", fn=hk.fetch_index_global,
        required=("code", "market", "name"),
        note="instrument_type=index/fx/rate；费半用 SOXX 代理带 is_proxy",
    ),
    "index_cn": KindSpec(
        kind="index_cn", label="国内指数（上证/深成/创业板）", entity="quote", zone="a_share",
        cfg_path="cross.index_cn", fn=hk.fetch_index_cn,
        required=("code", "market", "name"),
        note="market=INDEX_CN，instrument_type=index",
    ),
    # ---------------- 分时序列 ----------------
    "series": KindSpec(
        kind="series", label="分时序列（新浪5min + 腾讯1min）", entity="series", zone="mixed",
        cfg_path="series.series", fn=series.fetch_series,
        required=("code", "points", "scale", "source"),
        note="扩展实体；港股走腾讯 1min 聚合到 5min，不插值",
    ),
    # ---------------- 新闻 / 事件 ----------------
    "news": KindSpec(
        kind="news", label="快讯流（财联社/东财/新浪）", entity="news_stream", zone="mixed",
        cfg_path="news.news", fn=news.fetch_news,
        required=("news_id", "title", "publish_time", "source"),
        note="预实体，扩展 entity（契约 §8）",
    ),
    "event_trump": KindSpec(
        kind="event_trump", label="特朗普/政策/美联储事件流", entity="event", zone="trump",
        cfg_path="events.event_trump",
        fn=lambda **kw: events.fetch_events(zone="trump", **kw),
        required=("event_id", "event_type", "intensity", "mapped_sectors"),
    ),
    "event_ai": KindSpec(
        kind="event_ai", label="AI 事件流", entity="event", zone="ai",
        cfg_path="events.event_ai",
        fn=lambda **kw: events.fetch_events(zone="ai", **kw),
        required=("event_id", "event_type", "intensity", "mapped_sectors"),
    ),
}


def list_kinds(include_disabled: bool = False, cfg: Config | None = None) -> list[str]:
    cfg = cfg or get_config()
    return [k for k, s in REGISTRY.items() if include_disabled or cfg.enabled(s.cfg_path, default=True)]


def collect(kind: str, *, cfg: Config | None = None, client: HttpClient | None = None, **kwargs: Any) -> dict:
    """按 kind 调对应适配器，返回契约信封。参数原样透传（trade_date / max_pages / ...）。"""
    spec = REGISTRY.get(kind)
    if spec is None:
        raise KeyError(f"unknown kind '{kind}', available: {sorted(REGISTRY)}")
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    return spec.fn(cfg=cfg, client=client, **kwargs)


def collect_all(
    kinds: list[str] | None = None,
    *,
    cfg: Config | None = None,
    client: HttpClient | None = None,
    **kwargs: Any,
) -> dict[str, dict]:
    """批量采集。单个种类失败不影响其它（失败的信封带 x_degraded）。"""
    cfg = cfg or get_config()
    client = client or get_client(cfg)
    out: dict[str, dict] = {}
    for kind in (kinds or list(REGISTRY)):
        try:
            out[kind] = collect(kind, cfg=cfg, client=client, **kwargs)
        except Exception as e:  # noqa: BLE001 - 调度层不允许被单点异常打断
            spec = REGISTRY[kind]
            out[kind] = {
                "schema_version": cfg.schema_version,
                "entity": spec.entity,
                "zone": spec.zone,
                "trade_date": kwargs.get("trade_date"),
                "batch_id": f"failed-{kind}",
                "data_as_of": None,
                "produced_at": None,
                "stale": True,
                "source": {"name": f"{kind}@error", "endpoint": "", "fallback_used": True,
                           "http_status": None, "latency_ms": None},
                "count": 0,
                "records": [],
                "x_degraded": True,
                "x_error": f"{type(e).__name__}: {e}"[:400],
            }
    return out
