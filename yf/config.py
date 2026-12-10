"""配置加载：config/sources.yaml（主）+ config/rules/*.yaml（规则表）+ 环境变量覆盖。

优先级（后者覆盖前者）：
    内置默认值  <  config/sources.yaml  <  环境变量

环境变量（全部大写，前缀 YF_）：
    YF_ROOT             项目根目录（默认：本文件上一级的上级）
    YF_DATA_DIR         数据目录（默认 data）
    YF_CACHE_DIR        缓存目录（默认 data/cache）
    YF_FIXTURES_DIR     离线快照目录（默认 data/fixtures）
    YF_OFFLINE          =1 时全局离线：不发网络请求，只用 fixture/last-good
    YF_CFG__a__b__c=v   覆盖任意配置路径（'__' → '.'），如
                        YF_CFG__a_share__quote__max_pages=2
                        YF_CFG__collectors__lhb__enabled=0
    值自动转型：true/false/0x 数字/合法 JSON/其余按字符串。

YAML 解析优先用 PyYAML（本机已装 6.0.3）；缺失时退化为内置极小解析器
（仅支持本项目 sources.yaml 实际用到的语法：嵌套映射、列表、标量、行内 [] {}）。
"""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any, Mapping

try:  # pragma: no cover - 有 yaml 就用 yaml
    import yaml  # type: ignore

    _HAS_YAML = True
except Exception:  # pragma: no cover
    yaml = None  # type: ignore
    _HAS_YAML = False


# --------------------------------------------------------------------------- 极小 YAML 解析器（兜底）

def _mini_yaml(text: str) -> dict:
    """够用的 YAML 子集解析器：`key: value`、`- item`、`- key: value`、行内 [..] {..}。

    只用于「PyYAML 缺失」这一种异常情况，不追求兼容全语法。
    """
    import re as _re

    def cast(s: str) -> Any:
        t = s.strip()
        if not t:
            return None
        if t[0] in "[{":
            try:
                return json.loads(t.replace("'", '"'))
            except Exception:
                return t
        if (t[0] == t[-1]) and t[0] in "\"'":
            return t[1:-1]
        low = t.lower()
        if low in ("true", "yes", "on"):
            return True
        if low in ("false", "no", "off"):
            return False
        if low in ("null", "none", "~"):
            return None
        try:
            return int(t)
        except ValueError:
            pass
        try:
            return float(t)
        except ValueError:
            pass
        return t

    def split_kv(line: str) -> tuple[str, str] | None:
        m = _re.match(r"^([^:#]+?):(?:\s+(.*))?$", line)
        if not m:
            return None
        return m.group(1).strip(), (m.group(2) or "").strip()

    root: dict = {}
    stack: list[tuple[int, Any]] = [(-1, root)]
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        line = raw.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if line.startswith("- "):
            item = line[2:].strip()
            if not isinstance(parent, list):
                continue
            kv = split_kv(item)
            if kv:
                k, v = kv
                node: dict = {}
                node[k] = cast(v) if v else {}
                parent.append(node)
                stack.append((indent, node[k] if v else node))
            else:
                parent.append(cast(item))
            continue
        kv = split_kv(line)
        if not kv:
            continue
        key, val = kv
        if not isinstance(parent, dict):
            continue
        if val == "":
            # 看下一行是不是列表
            parent[key] = {}
            stack.append((indent, parent[key]))
        else:
            parent[key] = cast(val)
            stack.append((indent, parent[key]))
    return root


def _load_yaml_file(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    if _HAS_YAML:
        return yaml.safe_load(text) or {}
    return _mini_yaml(text)


# --------------------------------------------------------------------------- 默认值

_DEFAULTS: dict = {
    "version": 1,
    "project": "yf-finance-hub",
    "offline": False,
    "schema_version": "1.0.0",
    "paths": {
        "data_dir": "data",
        "cache_dir": "data/cache",
        "fixtures_dir": "data/fixtures",
        "raw_dir": "data/raw",
    },
    "calendar": {"holidays": []},
    "http": {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        ),
        "accept": "application/json, text/plain, */*",
        "accept_encoding": "gzip, deflate",
        "connect_timeout": 5.0,
        "read_timeout": 15.0,
        "save_raw": False,
        "retry": {
            "max_attempts": 3,
            "backoff_base_sec": 0.6,
            "backoff_factor": 2.0,
            "backoff_max_sec": 8.0,
            "jitter_sec": 0.25,
            "retry_status": [408, 425, 429, 500, 502, 503, 504],
            "backoff_429": [3.0, 8.0, 20.0],
        },
        "rate_limit": {
            "default": {"rate_per_sec": 4.0, "burst": 4, "jitter_ms": [200, 500]},
            "hosts": {},
        },
        "circuit": {"fail_threshold": 3, "open_sec": 1800, "treat_429_as_rate_limit": True},
    },
    "cache": {
        "enabled": True,
        "ttl_sec": {
            "quote": 60,
            "limit_up_pool": 90,
            "lhb": 86400,
            "sector_flow": 120,
            "stock_flow": 120,
            "hk_quote": 60,
            "southbound": 300,
            "news": 60,
            "event_trump": 600,
            "event_ai": 600,
        },
    },
}

_ENV_CFG_PREFIX = "YF_CFG__"


def _coerce(s: str) -> Any:
    t = s.strip()
    if not t:
        return ""
    low = t.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~"):
        return None
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        pass
    if t[0] in "[{":
        try:
            return json.loads(t)
        except Exception:
            return t
    return t


def _deep_merge(base: dict, over: Mapping) -> dict:
    for k, v in (over or {}).items():
        if isinstance(v, Mapping) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


class Config:
    """配置对象。所有路径都是绝对路径；所有取值都带默认值兜底。"""

    def __init__(self, root: str | os.PathLike | None = None, *, load_env: bool = True):
        env_root = os.environ.get("YF_ROOT") if load_env else None
        default_root = Path(__file__).resolve().parent.parent
        self.root = Path(env_root or root or default_root).resolve()
        self.config_dir = self.root / "config"
        self.raw: dict = copy.deepcopy(_DEFAULTS)
        self._paths_cache: dict[str, Path] = {}
        self._rules_cache: dict[str, dict] = {}
        self._loaded_files: list[str] = []
        self._load_sources()
        if load_env:
            self._apply_env()

    # -- 加载 ---------------------------------------------------------------
    def _load_sources(self) -> None:
        p = self.config_dir / "sources.yaml"
        data = _load_yaml_file(p)
        if data:
            _deep_merge(self.raw, data)
            self._loaded_files.append(str(p))

    def _apply_env(self) -> None:
        e = os.environ
        if e.get("YF_OFFLINE") is not None:
            self.raw["offline"] = _coerce(e["YF_OFFLINE"]) is True or str(e["YF_OFFLINE"]).strip() in ("1", "true", "yes", "on")
        if e.get("YF_DATA_DIR"):
            self.raw.setdefault("paths", {})["data_dir"] = e["YF_DATA_DIR"]
        if e.get("YF_CACHE_DIR"):
            self.raw.setdefault("paths", {})["cache_dir"] = e["YF_CACHE_DIR"]
        if e.get("YF_FIXTURES_DIR"):
            self.raw.setdefault("paths", {})["fixtures_dir"] = e["YF_FIXTURES_DIR"]
        if e.get("YF_RAW_DIR"):
            self.raw.setdefault("paths", {})["raw_dir"] = e["YF_RAW_DIR"]
        for k, v in e.items():
            if not k.startswith(_ENV_CFG_PREFIX):
                continue
            path = k[len(_ENV_CFG_PREFIX):].split("__")
            cur = self.raw
            for seg in path[:-1]:
                nxt = cur.get(seg)
                if not isinstance(nxt, dict):
                    nxt = {}
                    cur[seg] = nxt
                cur = nxt
            cur[path[-1]] = _coerce(v)
        # 覆盖后重新解析路径缓存
        self._paths_cache.clear()

    def reload(self) -> "Config":
        self.raw = copy.deepcopy(_DEFAULTS)
        self._rules_cache.clear()
        self._paths_cache.clear()
        self._loaded_files.clear()
        self._load_sources()
        self._apply_env()
        return self

    # -- 取值 ---------------------------------------------------------------
    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.raw
        for seg in str(dotted).split("."):
            if isinstance(cur, Mapping) and seg in cur:
                cur = cur[seg]
            elif isinstance(cur, list) and seg.isdigit() and int(seg) < len(cur):
                cur = cur[int(seg)]
            else:
                return default
        return default if cur is None else cur

    def enabled(self, dotted: str, default: bool = True) -> bool:
        """读 `enabled` 开关。支持带/不带 `collectors.` 前缀两种写法。"""
        dotted = str(dotted)
        prefixes = [dotted] if dotted.startswith("collectors.") else [f"collectors.{dotted}", dotted]
        for prefix in prefixes:
            v = self.get(f"{prefix}.enabled", None)
            if isinstance(v, bool):
                return v
            if isinstance(v, (int, str)):
                return str(v).strip().lower() not in ("0", "false", "no", "off", "")
        for prefix in prefixes:
            v = self.get(prefix, None)
            if isinstance(v, bool):
                return v
        return default

    # -- 路径 ---------------------------------------------------------------
    def path(self, name: str) -> Path:
        if name in self._paths_cache:
            return self._paths_cache[name]
        rel = self.get(f"paths.{name}", name) or name
        p = Path(rel)
        p = p if p.is_absolute() else (self.root / p)
        p = p.resolve()
        self._paths_cache[name] = p
        return p

    @property
    def data_dir(self) -> Path:
        return self.path("data_dir")

    @property
    def cache_dir(self) -> Path:
        return self.path("cache_dir")

    @property
    def fixtures_dir(self) -> Path:
        return self.path("fixtures_dir")

    @property
    def raw_dir(self) -> Path:
        return self.path("raw_dir")

    # -- 业务 ---------------------------------------------------------------
    @property
    def offline(self) -> bool:
        return bool(self.get("offline", False))

    @property
    def schema_version(self) -> str:
        return str(self.get("schema_version", "1.0.0"))

    @property
    def holidays(self) -> list[str]:
        hs = self.get("calendar.holidays", [])
        return [str(x) for x in (hs or [])]

    # -- 市场枚举（v1.1 前向兼容） ------------------------------------------
    @property
    def known_markets(self) -> list[str]:
        """市场枚举白名单**只在配置里维护**：v1.1 扩枚举只改 sources.yaml，不改代码。"""
        ms = self.get("markets.known", None)
        if not ms:
            return ["SH", "SZ", "BJ", "HK", "US", "INDEX_CN"]
        return [str(x).upper() for x in ms]

    def market_known(self, market: str | None) -> bool:
        if not market:
            return False
        return str(market).upper() in set(self.known_markets)

    @property
    def hk_equity_market(self) -> str:
        """港股个股唯一合法归属（只能出现在 hk_quote，不允许混进 quote）。"""
        return str(self.get("markets.hk_equity_market", "HK")).upper()

    def sources(self) -> dict:
        return self.get("sources", {}) or {}

    def source(self, source_id: str) -> dict:
        return (self.get(f"sources.{source_id}", {}) or {})

    def source_enabled(self, source_id: str) -> bool:
        s = self.source(source_id)
        return bool(s.get("enabled", True)) and bool(s) is not False

    def collectors(self) -> dict:
        return self.get("collectors", {}) or {}

    def kind_cfg(self, kind: str) -> dict:
        """kind 形如 'a_share.quote' / 'hk.hk_quote' / 'news.news' / 'events.event_trump'。"""
        parts = kind.split(".")
        node: Any = self.collectors()
        for seg in parts:
            if isinstance(node, Mapping):
                node = node.get(seg)
            else:
                return {}
        return node if isinstance(node, Mapping) else {}

    def ttl(self, kind_key: str) -> int:
        short = kind_key.split(".")[-1]
        return int(self.get(f"cache.ttl_sec.{short}", self.get("cache.ttl_sec.default", 60)) or 60)

    def rules(self, name: str) -> dict:
        if name in self._rules_cache:
            return self._rules_cache[name]
        p = self.config_dir / "rules" / f"{name}.yaml"
        data = _load_yaml_file(p)
        if data:
            self._loaded_files.append(str(p))
        self._rules_cache[name] = data
        return data


    def event_sources_limits(self) -> dict:
        """事件条数上限与官方保底（config/events_sources.yaml 的 `limits:` 块）。

        单独一个方法而不是塞进 `rules()`，是因为它属于**采集配置**，不是投研阈值；
        读法固定为 `cfg.event_sources_limits()`，避免各处自己 yaml.safe_load 出不同结果。
        """
        key = "events_sources:limits"
        if key in self._rules_cache:
            return self._rules_cache[key]
        p = self.config_dir / "events_sources.yaml"
        data = _load_yaml_file(p) or {}
        lim = dict(data.get("limits") or {})
        if data:
            self._loaded_files.append(str(p))
        self._rules_cache[key] = lim
        return lim

    def legal(self, name: str) -> dict:
        """法务文本（免责/版权）放 config/legal/，与业务规则分开，避免被当阈值随手改。"""
        key = f"legal:{name}"
        if key in self._rules_cache:
            return self._rules_cache[key]
        p = self.config_dir / "legal" / f"{name}.yaml"
        data = _load_yaml_file(p)
        if data:
            self._loaded_files.append(str(p))
        self._rules_cache[key] = data
        return data

    # -- 诊断 ---------------------------------------------------------------
    def describe(self) -> dict:
        return {
            "root": str(self.root),
            "offline": self.offline,
            "data_dir": str(self.data_dir),
            "cache_dir": str(self.cache_dir),
            "fixtures_dir": str(self.fixtures_dir),
            "sources": len(self.sources()),
            "collectors": list(self.collectors().keys()),
            "loaded_files": self._loaded_files,
            "yaml_backend": "pyyaml" if _HAS_YAML else "mini",
        }


_CFG: Config | None = None
_CFG_LOCK = threading.Lock()


def get_config(root: str | os.PathLike | None = None) -> Config:
    global _CFG
    with _CFG_LOCK:
        if _CFG is None:
            _CFG = Config(root=root)
        return _CFG


def reset_config(root: str | os.PathLike | None = None) -> Config:
    """测试用：丢弃单例并重新加载（环境变量变更后调用）。"""
    global _CFG
    with _CFG_LOCK:
        _CFG = Config(root=root)
        return _CFG
