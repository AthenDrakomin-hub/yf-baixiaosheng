"""YF 智能财经百晓生 · 数据采集层（t3）。

对外只暴露三件东西：
    from yf import get_config, collect          # 统一入口
    from yf.http import HttpClient              # 需要裸 HTTP 时

适配器清单（见 yf.collectors.REGISTRY）：
    quote / limit_up_pool / sector_flow / stock_flow / lhb        → A 股
    hk_quote / southbound                                        → 港股 + 南向
    news                                                         → 快讯流（预实体）
    event_trump / event_ai                                       → 事件流

选型结论（正文见 docs/tech-selection-collectors.md）
----------------------------------------------------
自研 requests 直连，**不引入 akshare / efinance / tushare 等采集库**：
  1. 契约刚性：本项目 data-contract.md 对字段名、单位（手/股、元/万）、比率（百分数）、
     空值语义（null≠0）都有硬约束，第三方库返回的是它自己的 DataFrame 列名与单位，
     套一层适配反而比直连更厚；
  2. 依赖轻：只能用 requests/pandas/标准库，akshare 拉动 py-mini-racer、lxml、openpyxl 等，
     efinance 依赖 pandas 旧版本区间，与 pandas 3.0.1 存在兼容风险；
  3. 可控性：限频、退避、熔断、主备切换、last-good 缓存、离线 fixture 都需要在
     HTTP 层统一实现（第三方库把这些藏在内部，改不动）；
  4. 已知上游变化：北向净买入已不可得、涨停池需 ut+date、龙虎榜需 filter，这些是
     "按源写死口径"的工作，直连最省事。
唯一反向考虑：akshare 的复权/板块成分/财报接口覆盖更广，缺失的两融、板块成分股
后续如需可用 akshare 作为**离线批处理**补充源，不进实时链路（已留 config 开关位）。
"""

from __future__ import annotations

__version__ = "1.0.0"
SCHEMA_VERSION = "1.0.0"

from .config import Config, get_config, reset_config  # noqa: E402
from .collectors import REGISTRY, collect, collect_all  # noqa: E402

__all__ = [
    "__version__",
    "SCHEMA_VERSION",
    "Config",
    "get_config",
    "reset_config",
    "REGISTRY",
    "collect",
    "collect_all",
]
