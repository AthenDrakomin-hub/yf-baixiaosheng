# -*- coding: utf-8 -*-
"""HTML → 干净 Markdown（t28）：自研轻量实现，不装 crawl4ai。

Crawl4AI 的核心价值不是「HTML 转 md」这个动作，而是**先做正文抽取再转换**：
整页转 md 会把导航、页脚、相关推荐、Cookie 提示全带进来，喂给下游等于喂噪声。
这里的做法（约 100 行，够用且可解释）：

  1. 去噪：删 `script/style/noscript/iframe/svg/nav/footer/header/aside/form/button`
     以及 class/id 命中 `nav|footer|header|sidebar|comment|ad|share|related|cookie|breadcrumb` 的块；
  2. 正文定位（密度启发式）：在 `article/main/div/section` 里按「文本长度 ÷ 标签数」打分，
     取分数最高的容器作为正文根；全页都没有时退回 `<body>`；
  3. 结构化转换：标题保留层级、段落保留、列表保列表、表格转 Markdown 表格（保留行列）；
  4. 元信息：`title`（h1 或 og:title 或 <title>）、`published_at`（meta/time 里的时间串，只认格式不猜时区）、
     `lang`（html[lang]）、`text_len`（正文纯文本长度，用于判断页面是不是空壳）。

不做的事（明确写下来，免得被当成缺陷）：不执行 JS（那是 fetch.py 的 Playwright 层的职责）、
不做摘要（下游 `yf.engine` 负责）、不翻译。
"""

from __future__ import annotations

import re
from typing import Any

try:
    from bs4 import BeautifulSoup, Tag
except Exception:  # pragma: no cover - bs4 已确认安装，这里只是兜底
    BeautifulSoup = None  # type: ignore
    Tag = None  # type: ignore

NOISE_TAGS = ("script", "style", "noscript", "iframe", "svg", "canvas", "form",
              "button", "nav", "footer", "header", "aside", "template")
NOISE_PAT = re.compile(
    r"(?:^|[-_])(nav|navbar|footer|header|sidebar|side-bar|comment|advert|ads?|share|"
    r"related|recommend|cookie|breadcrumb|toolbar|pagination|pager|popup|modal|subscribe)(?:$|[-_])",
    re.I)
# 否决词：类名里出现这些内容词就**不算**噪声。
# 踩过的坑：同花顺的行情表类名是 `m-pager-table`（分页表格组件），被 `pager` 规则当成翻页栏整块删掉，
# 结果正文抽取拿到的是旁边 148 字的「涨跌分布」小组件。加了否决词后表格才能留下。
CONTENT_VETO = ("table", "content", "article", "main", "list", "data", "quote",
                "news", "feed", "grid", "stock", "chart", "detail", "text", "body")
BLOCK_TAGS = ("p", "div", "section", "article", "li", "blockquote", "pre", "td", "th")


def _is_noise(tag: "Tag") -> bool:
    if tag is None or getattr(tag, "name", None) is None:
        return False
    if tag.name in NOISE_TAGS:
        return True
    attrs = getattr(tag, "attrs", None) or {}
    for attr in ("class", "id", "role"):
        v = attrs.get(attr)
        if not v:
            continue
        text = " ".join(v) if isinstance(v, list) else str(v)
        low = text.lower()
        if any(k in low for k in CONTENT_VETO):     # 内容词优先，别误删正文/表格
            continue
        if NOISE_PAT.search(text):
            return True
    return False


def _strip_noise(soup: "BeautifulSoup") -> None:
    for tag in soup.find_all(list(NOISE_TAGS)):
        tag.decompose()
    # 逐类名删块：decompose 之后同批迭代会碰到 attrs 已清空的节点，所以每轮重新取一遍并判空
    for attr in ("class", "id"):
        for tag in soup.find_all(attrs={attr: True}):
            try:
                if _is_noise(tag):
                    tag.decompose()
            except Exception:  # noqa: BLE001
                continue
    try:
        from bs4 import Comment

        for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
            c.extract()
    except Exception:  # noqa: BLE001
        pass


def _score_container(tag: "Tag") -> float:
    """正文密度打分。

    踩过的坑（记下来别再犯）：最初用 `字数 ÷ (标签数+1)`，结果小块的「昨日涨停今日收益 / 今收益：2.36%」
    这种 17 字小组件分数最高（17÷2≈8.5），比真正装着 20 行表格的容器（2000÷300≈6.7）还高，
    抽出来只剩一行字。修正三处：
      1. 字数 < 100 的容器直接判 0（正文不可能那么短）；
      2. 用指数 `chars**0.85 / tags**0.6`，让「大」比「稀」更重要；
      3. 链接密度惩罚（导航块链接字数占比高），含 ≥3 行表格的容器加成 2 倍。
    """
    try:
        text = tag.get_text(" ", strip=True)
    except Exception:  # noqa: BLE001
        return 0.0
    n_chars = len(re.sub(r"\s+", "", text))
    if n_chars < 100:
        return 0.0
    n_tags = len(tag.find_all(True)) + 1
    try:
        link_chars = sum(len(a.get_text(" ", strip=True)) for a in tag.find_all("a"))
    except Exception:  # noqa: BLE001
        link_chars = 0
    link_density = min(0.8, link_chars / max(1, n_chars))
    score = (n_chars ** 0.85) / (n_tags ** 0.6) * (1.0 - link_density)
    tables = tag.find_all("table") if getattr(tag, "find_all", None) else []
    if tables:
        rows = sum(len(t.find_all("tr")) for t in tables)
        if rows >= 3:
            score *= 2.0
    if tag.name in ("article", "main"):
        score *= 1.5
    return score


def pick_main(soup: "BeautifulSoup") -> "Tag":
    """选正文根。

    两类页面分开处理（踩坑后的结论）：
      * **表格型**（行情中心/榜单）：正文就是那张表。取行数最多的表，往上找一层不带大量导航的容器；
        不这么做的话，密度打分会被页面里「上涨：3934只 / 下跌：1303只」这种 148 字小组件抢走。
      * **文章/列表型**：密度分最高的容器，但要求字数 ≥ 最优候选的 30%，
        避免局部小块的「高密度」把正文挤掉。
    """
    tables = soup.find_all("table")
    if tables:
        best_t = max(tables, key=lambda t: len(t.find_all("tr")))
        if len(best_t.find_all("tr")) >= 3:
            parent = best_t.parent
            if parent is not None and len(parent.get_text(" ", strip=True)) < 8000:
                return parent
            return best_t

    scored: list[tuple[float, int, "Tag"]] = []
    for tag in soup.find_all(["article", "main", "div", "section"]):
        s = _score_container(tag)
        if s <= 0:
            continue
        scored.append((s, len(tag.get_text(" ", strip=True)), tag))
    if not scored:
        return soup.body or soup
    max_chars = max(c for _, c, _ in scored)
    floor = max(200, int(max_chars * 0.3))
    pool = [(s, c, t) for s, c, t in scored if c >= floor] or scored
    pool.sort(key=lambda x: -x[0])
    return pool[0][2]


def _inline_md(el: "Tag") -> str:
    """行内文本：保留 <a>/<strong>/<em>/<code> 的语义（图片只留 alt）。"""
    out: list[str] = []

    def walk(node: Any) -> None:
        if getattr(node, "name", None) is None:
            out.append(str(node))
            return
        name = node.name
        inner = lambda: "".join(_walk_to_str(node))  # noqa: E731
        if name == "br":
            out.append("\n")
        elif name in ("strong", "b"):
            out.append(f"**{inner()}**")
        elif name in ("em", "i"):
            out.append(f"*{inner()}*")
        elif name == "code":
            out.append(f"`{inner()}`")
        elif name == "a":
            href = node.get("href")
            txt = inner()
            out.append(f"[{txt}]({href})" if href else txt)
        elif name == "img":
            alt = node.get("alt") or node.get("title") or ""
            src = node.get("src") or ""
            out.append(f"![{alt}]({src})" if src else alt)
        else:
            out.append(inner())

    def _walk_to_str(node: Any) -> list[str]:
        buf: list[str] = []
        for child in (node.children if hasattr(node, "children") else []):
            if getattr(child, "name", None) is None:
                buf.append(str(child))
                continue
            if child.name == "br":
                buf.append("\n")
                continue
            txt = _inline_md(child)
            if child.name in ("strong", "b"):
                buf.append(f"**{child.get_text(' ', strip=True)}**")
            elif child.name in ("em", "i"):
                buf.append(f"*{child.get_text(' ', strip=True)}*")
            elif child.name == "a":
                href = child.get("href")
                t = child.get_text(" ", strip=True)
                buf.append(f"[{t}]({href})" if href else t)
            elif child.name == "img":
                alt = child.get("alt") or ""
                src = child.get("src") or ""
                buf.append(f"![{alt}]({src})" if src else alt)
            elif child.name == "code":
                buf.append(f"`{child.get_text(' ', strip=True)}`")
            else:
                buf.append(txt)
        return buf

    walk(el)
    return re.sub(r"[ \t]+", " ", "".join(out)).strip()


def _table_md(table: "Tag") -> str:
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = [_inline_md(td if getattr(td, "name", None) is None else td).replace("\n", " ").strip()
                 for td in tr.find_all(["th", "td"])]
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |",
           "|" + "|".join(["---"] * width) + "|"]
    for r in rows[1:]:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)


def to_markdown(root: "Tag") -> str:
    """把正文容器转成 Markdown（块级递归，行内交给 _inline_md）。"""
    lines: list[str] = []
    for el in root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol",
                             "table", "blockquote", "pre", "figure"], recursive=True):
        name = el.name
        if name and name[0] == "h" and name[1:].isdigit():
            level = int(name[1])
            txt = _inline_md(el)
            if txt:
                lines.append(f"{'#' * min(level + 1, 6)} {txt}")
        elif name == "p":
            txt = _inline_md(el)
            if txt:
                lines.append(txt)
        elif name in ("ul", "ol"):
            for i, li in enumerate(el.find_all("li", recursive=False), start=1):
                txt = _inline_md(li)
                if txt:
                    lines.append(f"{i}. {txt}" if name == "ol" else f"- {txt}")
        elif name == "table":
            md = _table_md(el)
            if md:
                lines.append(md)
        elif name == "blockquote":
            txt = el.get_text("\n", strip=True)
            if txt:
                lines.append("\n".join(f"> {ln}" for ln in txt.splitlines()))
        elif name == "pre":
            txt = el.get_text("\n", strip=False).strip()
            if txt:
                lines.append(f"```\n{txt}\n```")
    if not lines:                     # 兜底：页面没有标准块级标签
        txt = root.get_text("\n", strip=True)
        lines = [ln for ln in txt.splitlines() if ln.strip()]
    # 压缩空行
    out: list[str] = []
    for ln in lines:
        if ln.strip() or (out and out[-1].strip()):
            out.append(ln)
    return "\n\n".join(out).strip()


def _meta(soup: "BeautifulSoup") -> dict[str, Any]:
    title = ""
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(" ", strip=True)
    if not title:
        og = soup.find("meta", attrs={"property": "og:title"}) or soup.find("meta", attrs={"name": "og:title"})
        if og and og.get("content"):
            title = str(og.get("content")).strip()
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)

    published = ""
    for sel in ({"property": "article:published_time"}, {"name": "publishdate"},
                {"name": "pubdate"}, {"itemprop": "datePublished"}, {"name": "weibo:article:create_at"}):
        m = soup.find("meta", attrs=sel)
        if m and m.get("content"):
            published = str(m.get("content")).strip()
            break
    if not published:
        t = soup.find("time")
        if t:
            published = str(t.get("datetime") or t.get_text(" ", strip=True)).strip()

    lang = ""
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        lang = str(html_tag.get("lang")).strip()
    return {"title": title[:200], "published_at": published or None, "lang": lang or None}


def html_to_markdown(html_text: str, *, max_chars: int = 200_000,
                     main_selector: str | None = None) -> dict[str, Any]:
    r"""对外唯一入口：HTML → {md, title, published_at, lang, text_len}。

    `main_selector`：显式指定正文容器（`config\crawl.yaml` 里逐源可配）。
    启发式抽取在「正文由 JS 注入 + 旁边有大量推荐位」的页面上会选错（实测新浪 cj.sina.cn 文章页
    抽到的是相关推荐块），这种页面就靠这个参数钉死容器，比继续调启发式更省事、更可预期。

    `max_chars` 只截 HTML 输入（防止畸形超长页把内存打爆），md 本身不截断——
    截断正文会让下游以为「页面就这么多」，那是更坏的错。
    """
    if not html_text:
        return {"md": "", "title": "", "published_at": None, "lang": None,
                "text_len": 0, "x_error": "空 HTML"}
    if BeautifulSoup is None:
        return {"md": "", "title": "", "published_at": None, "lang": None,
                "text_len": 0, "x_error": "bs4 未安装"}
    soup = BeautifulSoup(html_text[:max_chars], "lxml")
    meta = _meta(soup)
    _strip_noise(soup)
    root = None
    if main_selector:
        try:
            root = soup.select_one(main_selector)
        except Exception:  # noqa: BLE001
            root = None
    if root is None:
        root = pick_main(soup)
    md = to_markdown(root)
    text_len = len(re.sub(r"\s+", "", root.get_text(" ", strip=True))) if root else 0
    return {"md": md, "title": meta["title"], "published_at": meta["published_at"],
            "lang": meta["lang"], "text_len": text_len,
            "x_root": (f"selector:{main_selector}" if main_selector and root is not None else getattr(root, "name", None))}
