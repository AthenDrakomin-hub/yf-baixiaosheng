"""字段映射引擎：把「源里的字段名」翻译成「契约字段名」。

配置驱动（config/sources.yaml 的 `field_map`），不在代码里堆 if/else，
这样接口改字段只需要改 YAML，不用动 Python。

spec 支持三种写法：
    f2: price                        # 简单改名
    f8: {to: turnover_rate}          # 显式对象
    p:  {to: price, scale: 0.001}    # 带换算（涨停池 p 是 ×1000 的整数）
    f13:{to: market, enum: {"1": "SH", "0": "SZ"}}
    zttj.days: {to: stat_days}       # 源字段是嵌套对象时用点号取

对象字段：
    to       目标字段名
    scale    乘数（默认 1.0）
    ndigits  小数位（给浮点做 round；比率类由调用方传 2）
    type     int / float / str / bool / date / datetime / hhmmss
    enum     值映射字典，命中不到走 default
    default  缺失/无法解析时的兜底值（默认 None）
    null_on  这些字符串值视为 null（如 "-"）
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .util import dg, num, parse_dt_iso, parse_hhmmss, to_int, trade_date_of, truthy

__all__ = ["normalize_spec", "map_fields", "map_many"]


def normalize_spec(spec: Any) -> tuple[str, dict]:
    """把 field_map 的一项规范成 (目标字段, 选项)。"""
    if isinstance(spec, str):
        return spec, {}
    if isinstance(spec, Mapping):
        to = spec.get("to") or spec.get("name")
        opts = {k: v for k, v in spec.items() if k not in ("to", "name")}
        if not to:
            return "", {}
        return str(to), opts
    return "", {}


def _get_raw(src: Mapping[str, Any], key: str) -> Any:
    if key in src:
        return src.get(key)
    if "." in key:
        return dg(src, *key.split("."))
    return None


def _cast(value: Any, opts: Mapping[str, Any]) -> Any:
    t = (opts.get("type") or "").lower()
    scale = float(opts.get("scale", 1.0) or 1.0)
    nd = opts.get("ndigits")
    null_on = opts.get("null_on") or ("", "-", "--", "null", "None", "nan", "N/A")
    if isinstance(value, str) and value.strip() in set(str(x) for x in null_on):
        return opts.get("default")
    if value is None:
        return opts.get("default")
    if t in ("int", "integer"):
        v = to_int(value, scale)
        return opts.get("default") if v is None else v
    if t in ("float", "number"):
        v = num(value, scale, None if nd is None else int(nd))
        return opts.get("default") if v is None else v
    if t == "str":
        s = str(value).strip()
        return opts.get("default") if not s else s
    if t == "bool":
        return truthy(value)
    if t == "date":
        return trade_date_of(value, opts.get("default"))
    if t == "datetime":
        return parse_dt_iso(value) or opts.get("default")
    if t == "hhmmss":
        return parse_hhmmss(value) or opts.get("default")
    # 无 type：按 scale 走数字，否则原样
    if scale != 1.0 or nd is not None:
        v = num(value, scale, None if nd is None else int(nd))
        return opts.get("default") if v is None else v
    return value


def map_fields(
    src: Mapping[str, Any],
    field_map: Mapping[str, Any],
    *,
    extra: Mapping[str, Any] | None = None,
) -> dict:
    """按 field_map 把一条源记录映射成契约字段。绝不抛 KeyError。"""
    out: dict[str, Any] = {}
    if not isinstance(src, Mapping):
        return out
    for key, spec in (field_map or {}).items():
        dest, opts = normalize_spec(spec)
        if not dest:
            continue
        raw = _get_raw(src, key)
        enum = opts.get("enum")
        if enum is not None:
            raw_key = str(raw).strip() if raw is not None else ""
            if raw_key in enum:
                out[dest] = enum[raw_key]
            elif "default" in opts:
                out[dest] = opts["default"]
            else:
                out[dest] = None
            continue
        out[dest] = _cast(raw, opts)
    if extra:
        out.update(extra)
    return out


def map_many(
    items: Iterable[Mapping[str, Any]],
    field_map: Mapping[str, Any],
    *,
    extra: Mapping[str, Any] | None = None,
) -> list[dict]:
    return [map_fields(it, field_map, extra=extra) for it in (items or []) if isinstance(it, Mapping)]
