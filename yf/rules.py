"""规则表执行器：板块词表 / 席位类型 / 事件映射与强度。

规则正文都在 config/rules/*.yaml，代码只负责执行：
  * 板块 BK 号允许留空，运行时用「实时板块字典」（sector_flow 的 last_good/fixture）按 em_names 反解；
  * 席位类型判定顺序敏感（机构 → 陆股通 → 其它），与契约 §3 一致；
  * 事件强度按契约 §6.1 四项加权求和，禁止人工直填。
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .cache import get_cache
from .config import Config, get_config
from .util import dg, norm_ws

__all__ = [
    "SectorVocabulary",
    "SeatTypeRules",
    "EventRules",
    "get_sectors",
    "get_seat_rules",
    "get_event_rules",
    "reset_rules",
]


class SectorVocabulary:
    def __init__(self, cfg: Config | None = None, name: str = "sectors"):
        self.cfg = cfg or get_config()
        self.raw = self.cfg.rules(name) or {}
        self._live: dict[str, str] | None = None
        self._code_cache: dict[str, str | None] = {}
        self.entries: list[dict] = list(self.raw.get("vocabulary") or [])
        for e in self.entries:
            e.setdefault("aliases", [])
            e.setdefault("em_names", [])
            e.setdefault("code", None)
            e.setdefault("key", e.get("name"))
        self.by_key = {str(e.get("key")): e for e in self.entries}
        self.by_name = {str(e.get("name")): e for e in self.entries}

    def _live_map(self) -> dict[str, str]:
        """从 sector_flow 的 last_good/fixture 取「板块名 -> BK 号」。"""
        if self._live is not None:
            return self._live
        m: dict[str, str] = {}
        try:
            cache = get_cache(self.cfg)
            hit = cache.last_good("sector_flow") or cache.load_fixture("sector_flow")
            env = hit.envelope if hit else None
            for rec in (dg(env, "records", default=[]) or []):
                nm, cd = rec.get("scope_name"), rec.get("scope_id")
                if nm and cd:
                    m[str(nm)] = str(cd)
        except Exception:  # noqa: BLE001 - 缺字典不该阻断采集
            m = {}
        self._live = m
        return m

    def resolve_code(self, entry: Mapping[str, Any]) -> str | None:
        key = str(entry.get("key") or entry.get("name"))
        if key in self._code_cache:
            return self._code_cache[key]
        code = entry.get("code")
        if code:
            self._code_cache[key] = str(code)
            return str(code)
        live = self._live_map()
        name = str(entry.get("name") or "")
        if name and name in live:
            self._code_cache[key] = live[name]
            return live[name]
        for cand in entry.get("em_names") or []:
            if cand in live:
                self._code_cache[key] = live[cand]
                return live[cand]
        for nm, cd in live.items():
            if name and (name in nm or nm in name):
                self._code_cache[key] = cd
                return cd
        self._code_cache[key] = None
        return None

    def enrich(self) -> "SectorVocabulary":
        """把能反解到的 code 回填到条目上。"""
        for e in self.entries:
            if not e.get("code"):
                c = self.resolve_code(e)
                if c:
                    e["code"] = c
        return self

    def match(self, text: str, *, limit: int = 8) -> list[dict]:
        """在文本里找板块词，返回 [{key,name,code,alias}]，按命中词长度降序。"""
        t = norm_ws(text)
        if not t:
            return []
        hits: list[tuple[int, dict]] = []
        for e in self.entries:
            for alias in [e.get("name")] + list(e.get("aliases") or []):
                a = str(alias or "").strip()
                if len(a) < 2:
                    continue
                if a in t:
                    hits.append((len(a), {"key": e.get("key"), "name": e.get("name"),
                                          "code": self.resolve_code(e), "alias": a}))
                    break
        hits.sort(key=lambda x: -x[0])
        out: list[dict] = []
        seen = set()
        for _, h in hits:
            if h["key"] in seen:
                continue
            seen.add(h["key"])
            out.append(h)
            if len(out) >= limit:
                break
        return out

    def entry(self, key_or_name: str) -> dict | None:
        return self.by_key.get(key_or_name) or self.by_name.get(key_or_name)


class SeatTypeRules:
    """契约 §3：按顺序命中，先命中先定。规则表可在控制台追加关键词。"""

    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or get_config()
        self.raw = self.cfg.rules("seat_type") or {}
        self.rules: list[dict] = list(self.raw.get("rules") or [])

    def classify(self, seat_name: Any) -> str:
        name = str(seat_name or "")
        for rule in self.rules:
            kws = rule.get("keywords") or []
            if any(k and k in name for k in kws):
                return str(rule.get("seat_type") or "broker_seat")
        return str(self.raw.get("default") or "broker_seat")


class EventRules:
    def __init__(self, cfg: Config | None = None, name: str = "event_mapping"):
        self.cfg = cfg or get_config()
        self.raw = self.cfg.rules(name) or {}
        self.types: dict[str, dict] = dict(self.raw.get("event_types") or {})
        self.credibility: dict[str, int] = dict(self.raw.get("credibility") or {})
        self.novelty: dict[str, int] = dict(self.raw.get("novelty") or {})
        self.scope_cfg: dict = dict(self.raw.get("scope") or {})
        self.relation_weight: dict[str, float] = dict(self.raw.get("relation_weight") or {})
        self._compiled: dict[str, list[tuple[re.Pattern, int]]] = {}
        for t, spec in self.types.items():
            rules = []
            for r in (spec.get("magnitude_rules") or []):
                try:
                    rules.append((re.compile(str(r.get("pattern")), re.I), int(r.get("score", 0))))
                except re.error:
                    continue
            self._compiled[t] = rules

    def classify(self, text: str, *, allowed_types: Iterable[str] | None = None) -> list[dict]:
        """返回 [{event_type, hits:[...], zone}]，按命中词数排序。"""
        t = norm_ws(text)
        if not t:
            return []
        allowed = set(allowed_types) if allowed_types else None
        low = t.lower()
        out = []
        for etype, spec in self.types.items():
            if allowed is not None and etype not in allowed:
                continue
            hits = []
            for kw in (spec.get("keywords_zh") or []):
                if kw and str(kw) in t:
                    hits.append(str(kw))
            for kw in (spec.get("keywords_en") or []):
                k = str(kw).lower()
                if k and re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", low):
                    hits.append(str(kw))
            if hits:
                out.append({"event_type": etype, "hits": hits, "zone": (spec.get("zones") or [None])[0]})
        out.sort(key=lambda x: -len(x["hits"]))
        return out

    def zone_of(self, event_type: str, default: str = "trump") -> str:
        spec = self.types.get(event_type) or {}
        zones = spec.get("zones") or []
        return str(zones[0]) if zones else default

    def magnitude(self, event_type: str, text: str) -> int:
        spec = self.types.get(event_type) or {}
        for pat, score in self._compiled.get(event_type, []):
            if pat.search(text or ""):
                return score
        return int(spec.get("default_magnitude", 10))

    def credibility_of(self, source_type: str) -> int:
        return int(self.credibility.get(str(source_type), 14))

    def novelty_of(self, rank: str) -> int:
        return int(self.novelty.get(str(rank), 0))

    def sectors_of(self, event_type: str, vocab: SectorVocabulary) -> list[dict]:
        spec = self.types.get(event_type) or {}
        out = []
        for s in (spec.get("sectors") or []):
            key = s.get("key") or s.get("name")
            entry = vocab.entry(str(key)) if key else None
            name = (entry or {}).get("name") or s.get("name") or key
            code = (entry or {}).get("code") or s.get("code")
            out.append(
                {
                    "sector_code": code or f"UNMAPPED:{key}",
                    "sector_name": name,
                    "relation": s.get("relation", "direct"),
                    "direction": s.get("direction", "negative"),
                    "exposure": float(s.get("exposure", 0.8)),
                    "rationale": s.get("rationale") or spec.get("rationale_default") or "",
                }
            )
        return out

    def intensity(self, *, sector_count: int, magnitude: int, credibility: int, novelty: int) -> dict:
        """契约 §6.1：scope + magnitude + credibility + novelty，截断到 100。"""
        per = int(self.scope_cfg.get("per_sector", 8))
        bonuses = sorted(
            ((float(b.get("threshold", 0)), int(b.get("score", 0))) for b in (self.scope_cfg.get("exposure_bonus") or [])),
            key=lambda x: -x[0],
        )
        bonus = 0
        for threshold, score in bonuses:
            if magnitude >= threshold:
                bonus = score
                break
        scope_score = min(int(self.scope_cfg.get("max_scope_score", 40)), per * max(0, sector_count) + bonus)
        raw_total = scope_score + magnitude + credibility + novelty
        return {
            "scope_score": scope_score,
            "magnitude_score": int(magnitude),
            "credibility_score": int(credibility),
            "novelty_score": int(novelty),
            "raw_total": int(raw_total),
            "intensity": int(min(100, raw_total)),
            "rules_version": str(self.raw.get("version", 1)),
        }

    def strength(self, intensity: int, relation: str, exposure: float) -> int:
        w = float(self.relation_weight.get(str(relation), 1.0))
        exposure = max(0.6, min(1.0, float(exposure or 0.8)))
        return int(round(intensity * w * exposure))


_SECTORS: SectorVocabulary | None = None
_SEATS: SeatTypeRules | None = None
_EVENTS: EventRules | None = None


def get_sectors(cfg: Config | None = None) -> SectorVocabulary:
    global _SECTORS
    if _SECTORS is None or (cfg is not None and _SECTORS.cfg is not cfg):
        _SECTORS = SectorVocabulary(cfg).enrich()
    return _SECTORS


def get_seat_rules(cfg: Config | None = None) -> SeatTypeRules:
    global _SEATS
    if _SEATS is None or (cfg is not None and _SEATS.cfg is not cfg):
        _SEATS = SeatTypeRules(cfg)
    return _SEATS


def get_event_rules(cfg: Config | None = None) -> EventRules:
    global _EVENTS
    if _EVENTS is None or (cfg is not None and _EVENTS.cfg is not cfg):
        _EVENTS = EventRules(cfg)
    return _EVENTS


def reset_rules() -> None:
    global _SECTORS, _SEATS, _EVENTS
    _SECTORS = _SEATS = _EVENTS = None
