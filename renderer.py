"""Static HTML editorial morning paper renderer with progressive disclosure.

Default view shows crisp outlines for fast 1-minute scanning.
Every card expands inline to reveal rich factual detail + industry impact,
plus a global Outline/Detail toggle and instant keyword filter.
"""

from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any

DOCS_DIR = pathlib.Path(__file__).resolve().parent / "docs"
ARCHIVE_DIR = DOCS_DIR / "archive"
_LABEL_RE = re.compile(r"^(【[^】]{1,12}】)\s*(.*)$")


def _render_detail_paragraphs(text: Any) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    lines = [ln.strip() for ln in raw.replace("\\n", "\n").splitlines() if ln.strip()]
    out = []
    for ln in lines:
        m = _LABEL_RE.match(ln)
        if m:
            out.append(f'<p class="detail-para"><strong>{_esc(m.group(1))}</strong>{_esc(m.group(2))}</p>')
        else:
            out.append(f'<p class="detail-para">{_esc(ln)}</p>')
    return "\n      ".join(out)


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _safe_url(url: Any) -> str:
    u = str(url or "").strip()
    if u.startswith(("https://", "http://")):
        return _esc(u)
    return "#"


def _render_news_cards(items: list[dict[str, Any]], show_tag: bool = False) -> str:
    if not items:
        return '<p class="empty">今日暂无高相关性更新</p>'
    parts = ['<div class="card-list">']
    for it in items:
        title = _esc(it.get("title", ""))
        summary = _esc(it.get("summary", ""))
        detail_html = _render_detail_paragraphs(it.get("detail", "") or it.get("summary", ""))
        impact = _esc(it.get("impact", ""))
        source = _esc(it.get("source", ""))
        url = _safe_url(it.get("url", ""))
        tag_raw = str(it.get("tag", "")) if show_tag else ""
        tag_html = f'<span class="tag">{_esc(tag_raw)}</span>' if tag_raw else ""
        search_blob = _esc(f"{it.get('title','')} {it.get('summary','')} {it.get('detail','')} {it.get('impact','')} {it.get('source','')} {tag_raw}".lower())
        impact_html = (
            f'<div class="impact-box"><strong>观察要点：</strong>{impact}</div>' if impact else ""
        )
        parts.append(
            f"""<article class="card" data-search="{search_blob}">
  <div class="card-meta">{tag_html}<span class="source">{source}</span></div>
  <h3><a href="{url}" target="_blank" rel="noopener noreferrer">{title}</a></h3>
  <p class="outline">{summary}</p>
  <details class="card-details">
    <summary class="detail-trigger">
      <span class="trigger-text"><span class="lbl-closed">展开深度解读</span><span class="lbl-open">收起深度解读</span> <span class="chev">▾</span></span>
      <a class="ext-link" href="{url}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">原文 ↗</a>
    </summary>
    <div class="detail-drawer">
      {detail_html}
      {impact_html}
      <div class="drawer-foot"><a href="{url}" target="_blank" rel="noopener noreferrer">前往 {source or '原文'} 阅读完整报道 ↗</a></div>
    </div>
  </details>
</article>"""
        )
    parts.append("</div>")
    return "\n".join(parts)


def _render_bloggers(items: list[dict[str, Any]]) -> str:
    if not items:
        return '<p class="empty">近 72 小时关注博主暂无新动态</p>'
    parts = ['<div class="card-list">']
    for b in items:
        name = _esc(b.get("name", ""))
        cat = _esc(b.get("category", ""))
        plat = _esc(b.get("platform", ""))
        title = _esc(b.get("title", ""))
        pub = _esc(b.get("pub_date", ""))
        dur = _esc(b.get("duration_str", ""))
        play = _esc(b.get("play_str", ""))
        meta_extras = " · ".join(x for x in (pub, dur, play) if x)
        meta_extras_html = f'<span class="b-date">· {meta_extras}</span>' if meta_extras else ""
        t_src = str(b.get("transcript_source") or "meta")
        if plat == "研报图文同步":
            t_label, t_cls = "📰 研报图文", "ts-rich"
            ext_label, drawer_label = "查看原文 ↗", "打开原文阅读全文 ↗"
        else:
            t_map = {
                "asr": ("🎙️ 音频原话转写", "ts-rich"),
                "bili_sub": ("📝 B站官方字幕", "ts-rich"),
                "yt_sub": ("📝 YouTube原文字幕", "ts-rich"),
            }
            t_label, t_cls = t_map.get(t_src, ("💬 简介与热评", "ts-meta"))
            ext_label, drawer_label = "去观看 ↗", f"打开 {plat} 观看原视频 ↗"
        t_badge_html = f'<span class="t-badge {t_cls}">{t_label}</span>'
        fresh_html = '<span class="fresh-badge fresh-new">🆕 24h新更</span>'
        takeaway = _esc(b.get("takeaway", ""))
        detail_html = _render_detail_paragraphs(b.get("detail", "") or b.get("takeaway", ""))
        worth = str(b.get("worth_watching", "了解即可"))
        worth_cls = "w-high" if "强烈" in worth else ("w-mid" if "值得" in worth else "w-low")
        url = _safe_url(b.get("url", ""))
        search_blob = _esc(f"{b.get('name','')} {b.get('category','')} {b.get('platform','')} {b.get('title','')} {b.get('takeaway','')} {b.get('detail','')}".lower())
        parts.append(
            f"""<article class="b-card" data-search="{search_blob}">
  <div class="b-head">
    <span class="b-name">{name}</span>
    <span class="b-badge">{plat} · {cat}</span>
    {t_badge_html}
    {fresh_html}
    {meta_extras_html}
    <span class="b-worth {worth_cls}">{_esc(worth)}</span>
  </div>
  <h3><a href="{url}" target="_blank" rel="noopener noreferrer">{title}</a></h3>
  <p class="outline">{takeaway}</p>
  <details class="card-details">
    <summary class="detail-trigger">
      <span class="trigger-text"><span class="lbl-closed">展开内容看点</span><span class="lbl-open">收起内容看点</span> <span class="chev">▾</span></span>
      <a class="ext-link" href="{url}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()">{ext_label}</a>
    </summary>
    <div class="detail-drawer">
      {detail_html}
      <div class="drawer-foot"><a href="{url}" target="_blank" rel="noopener noreferrer">{drawer_label}</a></div>
    </div>
  </details>
</article>"""
        )
    parts.append("</div>")
    return "\n".join(parts)


def _render_hot_col(title: str, icon: str, items: list[dict[str, Any]]) -> str:
    rows = []
    for idx, it in enumerate(items, 1):
        t = _esc(it.get("title", ""))
        note = _esc(it.get("note", ""))
        url = _safe_url(it.get("url", ""))
        note_html = f'<span class="hot-note">{note}</span>' if note else ""
        rows.append(
            f'<li><span class="rank">{idx}</span>'
            f'<div class="hot-body"><a href="{url}" target="_blank" rel="noopener noreferrer">{t}</a>{note_html}</div></li>'
        )
    inner = "\n".join(rows) if rows else '<li class="empty">暂未获取到榜单</li>'
    return f"""<div class="hot-col">
  <h3>{icon} {_esc(title)}</h3>
  <ol>{inner}</ol>
</div>"""


def build_html(briefing: dict[str, Any], is_archive: bool = False) -> str:
    date_str = _esc(briefing.get("date_str", ""))
    meta = briefing.get("_meta") or {}
    gen_at = _esc(meta.get("generated_at") or date_str)
    mode = meta.get("mode", "deepseek")
    cost = meta.get("est_cost_rmb")
    meta_badge = f"DeepSeek 提纯 · 约 ¥{cost:.4f}" if (mode == "deepseek" and isinstance(cost, (int, float))) else "基础聚合模式"
    archive_json_path = "./index.json" if is_archive else "./archive/index.json"
    archive_link_prefix = "./" if is_archive else "./archive/"
    home_link = "../index.html" if is_archive else "./index.html"

    headlines = briefing.get("headline_summary") or []
    headline_html = "\n".join(f"<li>{_esc(h)}</li>" for h in headlines)

    maritime = briefing.get("maritime") or {}
    roro_items = maritime.get("roro_auto") or []
    freight_items = maritime.get("freight_carriers") or []
    roro_html = _render_news_cards(roro_items, show_tag=True)
    freight_html = _render_news_cards(freight_items, show_tag=True)
    m_count = len(roro_items) + len(freight_items)

    verticals = briefing.get("verticals") or {}
    fin_items = verticals.get("finance") or []
    pol_items = verticals.get("politics") or []
    ai_items = verticals.get("ai_tech") or []
    fin_html = _render_news_cards(fin_items)
    pol_html = _render_news_cards(pol_items)
    ai_html = _render_news_cards(ai_items)

    blogger_items = briefing.get("bloggers") or []
    bloggers_html = _render_bloggers(blogger_items)

    hot = briefing.get("hot_lists") or {}
    hot_html = "\n".join(
        [
            _render_hot_col("抖音热榜", "🎵", hot.get("douyin") or []),
            _render_hot_col("微博热搜", "🔥", hot.get("weibo") or []),
        ]
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>每日雷达早报 · {date_str}</title>
<style>
  :root {{
    --bg: #f6f3ed;
    --surface: #fffdf9;
    --surface-soft: #f0ebe1;
    --drawer: #f4f1ea;
    --text: #1c1917;
    --muted: #57534e;
    --line: #e2dacb;
    --accent: #0f4c5c;
    --accent-soft: #e0eef2;
    --impact-bg: #eef7f5;
    --impact-border: #0f766e;
    --shadow: 0 1px 2px rgba(28, 25, 23, 0.04), 0 8px 20px rgba(28, 25, 23, 0.03);
  }}
  [data-theme="dark"] {{
    --bg: #111315;
    --surface: #1a1d21;
    --surface-soft: #23272e;
    --drawer: #14171a;
    --text: #f3f4f6;
    --muted: #9ca3af;
    --line: #2d323a;
    --accent: #5eead4;
    --accent-soft: #133130;
    --impact-bg: #122625;
    --impact-border: #2dd4bf;
    --shadow: none;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.65;
  }}
  a {{ color: inherit; text-decoration: none; }}
  a:hover {{ color: var(--accent); text-decoration: underline; }}
  .container {{ max-width: 960px; margin: 0 auto; padding: 22px 16px 64px; }}
  .masthead {{
    border-top: 4px solid var(--text);
    border-bottom: 1px solid var(--line);
    padding: 16px 0 14px;
    margin-bottom: 12px;
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    justify-content: space-between;
    gap: 12px;
  }}
  .brand-kicker {{ font-size: 11.5px; letter-spacing: 0.14em; color: var(--muted); text-transform: uppercase; }}
  .masthead h1 {{
    margin: 4px 0 0;
    font-size: clamp(26px, 5vw, 36px);
    font-family: Georgia, "Songti SC", "STSong", serif;
    letter-spacing: -0.02em;
    line-height: 1.15;
  }}
  .masthead-right {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 13px; }}
  .pill-btn, .archive-select {{
    background: var(--surface);
    color: var(--text);
    border: 1px solid var(--line);
    border-radius: 999px;
    padding: 6px 12px;
    font-size: 12.5px;
    cursor: pointer;
  }}
  .pill-btn.primary {{
    background: var(--accent);
    color: #fff;
    border-color: var(--accent);
    font-weight: 600;
  }}
  [data-theme="dark"] .pill-btn.primary {{ color: #0c1f1e; }}
  .meta-line {{ display: flex; flex-wrap: wrap; gap: 12px; font-size: 12.5px; color: var(--muted); margin-bottom: 14px; }}
  .sticky-controls {{
    position: sticky;
    top: 0;
    z-index: 20;
    background: color-mix(in srgb, var(--bg) 93%, transparent);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--line);
    padding: 10px 0;
    margin-bottom: 22px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .nav-bar {{
    display: flex;
    gap: 7px;
    overflow-x: auto;
    scrollbar-width: none;
  }}
  .nav-bar::-webkit-scrollbar {{ display: none; }}
  .nav-pill {{
    flex: 0 0 auto;
    padding: 5px 12px;
    border-radius: 999px;
    background: var(--surface);
    border: 1px solid var(--line);
    font-size: 12.5px;
    font-weight: 500;
    white-space: nowrap;
  }}
  .nav-pill:hover {{ background: var(--accent-soft); border-color: var(--accent); text-decoration: none; }}
  .tool-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
  .search-input {{
    flex: 1 1 200px;
    min-width: 160px;
    padding: 6px 12px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--text);
    font-size: 13px;
    outline: none;
  }}
  .search-input:focus {{ border-color: var(--accent); }}
  .filter-hint {{ font-size: 12px; color: var(--muted); }}
  .summary-box {{
    background: var(--surface);
    border-left: 4px solid var(--accent);
    border-radius: 12px;
    padding: 16px 20px;
    margin-bottom: 28px;
    box-shadow: var(--shadow);
  }}
  .summary-box h2 {{ margin: 0 0 8px; font-size: 15.5px; color: var(--accent); }}
  .summary-box ul {{ margin: 0; padding-left: 19px; }}
  .summary-box li {{ margin-bottom: 6px; font-size: 14.8px; }}
  .tip-banner {{
    margin-top: 10px;
    font-size: 12px;
    color: var(--muted);
  }}
  section {{ margin-bottom: 34px; scroll-margin-top: 112px; }}
  .sec-head {{
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    border-bottom: 2px solid var(--line);
    padding-bottom: 7px;
    margin-bottom: 14px;
    gap: 8px;
  }}
  .sec-head h2 {{ margin: 0; font-size: 20px; font-weight: 700; }}
  .sec-head span {{ font-size: 12px; color: var(--muted); }}
  .sub-title {{ margin: 16px 0 10px; font-size: 14.5px; font-weight: 700; color: var(--accent); }}
  .card-list {{ display: flex; flex-direction: column; gap: 11px; }}
  .card, .b-card {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 14px 16px;
    box-shadow: var(--shadow);
    transition: border-color 0.15s ease;
  }}
  .card:hover, .b-card:hover {{ border-color: color-mix(in srgb, var(--accent) 45%, var(--line)); }}
  .hidden {{ display: none !important; }}
  .card-meta {{ display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); margin-bottom: 4px; }}
  .tag {{
    background: var(--accent-soft);
    color: var(--accent);
    padding: 1px 8px;
    border-radius: 6px;
    font-weight: 600;
    font-size: 11.5px;
  }}
  .card h3, .b-card h3 {{ margin: 0 0 5px; font-size: 16px; line-height: 1.4; }}
  .outline {{ margin: 0; font-size: 14.2px; color: var(--muted); }}
  .b-head {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-bottom: 5px; }}
  .b-name {{ font-weight: 700; font-size: 14.5px; }}
  .b-badge {{ font-size: 11.5px; color: var(--muted); background: var(--surface-soft); padding: 1px 7px; border-radius: 6px; }}
  .t-badge {{ font-size: 11.2px; padding: 1px 7px; border-radius: 6px; font-weight: 600; }}
  .ts-rich {{ background: #e0f2fe; color: #075985; }}
  .ts-meta {{ background: var(--surface-soft); color: var(--muted); font-weight: 500; }}
  [data-theme="dark"] .ts-rich {{ background: #0c4a6e; color: #bae6fd; }}
  .fresh-badge {{ font-size: 11px; padding: 1px 6px; border-radius: 6px; }}
  .fresh-new {{ background: #fef2f2; color: #b91c1c; font-weight: 600; }}
  .fresh-old {{ background: var(--surface-soft); color: var(--muted); }}
  [data-theme="dark"] .fresh-new {{ background: #450a0a; color: #fecaca; }}
  .b-date {{ font-size: 12px; color: var(--muted); }}
  .b-worth {{ margin-left: auto; font-size: 11.5px; font-weight: 600; padding: 1px 8px; border-radius: 999px; }}
  .w-high {{ background: #dcfce7; color: #166534; }}
  .w-mid {{ background: #fef3c7; color: #92400e; }}
  .w-low {{ background: var(--surface-soft); color: var(--muted); }}
  [data-theme="dark"] .w-high {{ background: #14532d; color: #bbf7d0; }}
  [data-theme="dark"] .w-mid {{ background: #78350f; color: #fde68a; }}
  .card-details {{ margin-top: 9px; border-top: 1px dashed var(--line); padding-top: 8px; }}
  .detail-trigger {{
    list-style: none;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12.8px;
    font-weight: 600;
    color: var(--accent);
    user-select: none;
  }}
  .detail-trigger::-webkit-details-marker {{ display: none; }}
  .trigger-text {{ display: inline-flex; align-items: center; gap: 4px; }}
  .chev {{ display: inline-block; transition: transform 0.18s ease; }}
  .card-details[open] .chev {{ transform: rotate(180deg); }}
  .lbl-open {{ display: none; }}
  .card-details[open] .lbl-closed {{ display: none; }}
  .card-details[open] .lbl-open {{ display: inline; }}
  .ext-link {{ font-size: 12.5px; font-weight: 500; color: var(--muted); }}
  .ext-link:hover {{ color: var(--accent); }}
  .detail-drawer {{
    margin-top: 10px;
    background: var(--drawer);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 12px 14px;
    font-size: 14px;
    line-height: 1.7;
  }}
  .detail-text {{ margin: 0; color: var(--text); }}
  .detail-para {{ margin: 0 0 8px; color: var(--text); font-size: 14px; line-height: 1.75; }}
  .detail-para:last-of-type {{ margin-bottom: 0; }}
  .detail-para strong {{ color: var(--accent); margin-right: 4px; }}
  .impact-box {{
    margin-top: 9px;
    padding: 8px 11px;
    border-left: 3px solid var(--impact-border);
    background: var(--impact-bg);
    border-radius: 6px;
    font-size: 13.4px;
    color: var(--text);
  }}
  .drawer-foot {{ margin-top: 9px; font-size: 12.5px; color: var(--accent); font-weight: 500; }}
  .hot-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; }}
  .hot-col {{
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 14px 16px;
    box-shadow: var(--shadow);
  }}
  .hot-col h3 {{ margin: 0 0 10px; font-size: 16px; border-bottom: 1px solid var(--line); padding-bottom: 6px; }}
  .hot-col ol {{ list-style: none; margin: 0; padding: 0; }}
  .hot-col li {{ display: flex; gap: 10px; padding: 6px 0; border-bottom: 1px dashed var(--line); font-size: 13.8px; }}
  .hot-col li:last-child {{ border-bottom: none; }}
  .rank {{
    flex: 0 0 22px; height: 22px; border-radius: 6px;
    background: var(--surface-soft); color: var(--muted);
    font-size: 12px; font-weight: 700;
    display: inline-flex; align-items: center; justify-content: center;
    margin-top: 2px;
  }}
  .hot-col li:nth-child(-n+3) .rank {{ background: var(--accent); color: #fff; }}
  [data-theme="dark"] .hot-col li:nth-child(-n+3) .rank {{ color: #0b1918; }}
  .hot-body {{ display: flex; flex-direction: column; gap: 2px; }}
  .hot-note {{ font-size: 11.5px; color: var(--muted); }}
  .empty {{ color: var(--muted); font-size: 13.5px; font-style: italic; }}
  footer {{
    border-top: 1px solid var(--line);
    padding-top: 18px;
    margin-top: 28px;
    font-size: 12.5px;
    color: var(--muted);
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 8px;
  }}
  @media (max-width: 640px) {{
    .container {{ padding: 14px 12px 48px; }}
    .card, .b-card {{ padding: 13px 14px; }}
    section {{ scroll-margin-top: 126px; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header class="masthead">
    <div>
      <div class="brand-kicker">DAILY RADAR · 大纲速览 × 深度解读</div>
      <h1><a href="{home_link}">每日雷达早报</a></h1>
    </div>
    <div class="masthead-right">
      <select id="archiveSelect" class="archive-select" aria-label="历史归档">
        <option value="">往期归档 ({date_str})</option>
      </select>
      <button id="themeToggle" class="pill-btn" type="button">深色模式</button>
    </div>
  </header>

  <div class="meta-line">
    <span>📅 期号：{date_str}</span>
    <span>⏱ 生成：{gen_at}</span>
    <span>⚙️ {meta_badge}</span>
  </div>

  <div class="sticky-controls">
    <nav class="nav-bar" aria-label="栏目导航">
      <a class="nav-pill" href="#headline">今日速览</a>
      <a class="nav-pill" href="#maritime">🚢 海运滚装</a>
      <a class="nav-pill" href="#finance">💰 财经金融</a>
      <a class="nav-pill" href="#politics">🌍 时政国际</a>
      <a class="nav-pill" href="#ai">🤖 AI科技</a>
      <a class="nav-pill" href="#bloggers">🎬 博主更新</a>
      <a class="nav-pill" href="#hot">🔥 抖微热榜</a>
    </nav>
    <div class="tool-row">
      <button id="expandAllBtn" class="pill-btn primary" type="button">展开全部详情</button>
      <input id="searchInput" class="search-input" type="search" placeholder="筛选关键词，如：滚装 / 比亚迪 / 美债 / OpenAI…" />
      <span id="filterHint" class="filter-hint"></span>
    </div>
  </div>

  <section id="headline" class="summary-box">
    <h2>⚡ 今日核心速览（30 秒扫完）</h2>
    <ul>
      {headline_html}
    </ul>
    <div class="tip-banner">💡 默认展示精简大纲，点击任意卡片下方的「展开深度解读」即可查看详细事实与行业洞察。</div>
  </section>

  <section id="maritime">
    <div class="sec-head">
      <h2>🚢 海运垂直专栏</h2>
      <span>汽车出口 · 滚装船 · 货代 · 主流船公司 · 共 {m_count} 条</span>
    </div>
    <div class="sub-title">滚装船（PCTC / Ro-Ro）与汽车出口（{len(roro_items)} 条）</div>
    {roro_html}
    <div class="sub-title">货代运价与主流船公司动态（{len(freight_items)} 条）</div>
    {freight_html}
  </section>

  <section id="finance">
    <div class="sec-head">
      <h2>💰 财经金融精选</h2>
      <span>华尔街见闻 · 财联社 · 格隆汇 · 金十 · 宏观 · 共 {len(fin_items)} 条</span>
    </div>
    {fin_html}
  </section>

  <section id="politics">
    <div class="sec-head">
      <h2>🌍 时政与国际局势</h2>
      <span>联合早报 · 澎湃 · 参考消息 · BBC中文 · DW中文 · 共 {len(pol_items)} 条</span>
    </div>
    {pol_html}
  </section>

  <section id="ai">
    <div class="sec-head">
      <h2>🤖 AI 与科技前沿</h2>
      <span>量子位 · IT之家 · TechCrunch · The Verge · HN · 共 {len(ai_items)} 条</span>
    </div>
    {ai_html}
  </section>

  <section id="bloggers">
    <div class="sec-head">
      <h2>🎬 关注博主最新动态</h2>
      <span>共 {len(blogger_items)} 条动态 · 近24h全量收录，自动去重不重复</span>
    </div>
    {bloggers_html}
  </section>

  <section id="hot">
    <div class="sec-head">
      <h2>🔥 抖音 &amp; 微博热榜</h2>
      <span>防止和大众热点脱节</span>
    </div>
    <div class="hot-grid">
      {hot_html}
    </div>
  </section>

  <footer>
    <span>Daily Radar · 自动聚合生成，新闻版权归原媒体与创作者所有</span>
    <span>每天北京时间 07:30 云端自动更新（cron-job.org 准点触发 · DeepSeek 半价时段）</span>
  </footer>
</div>

<script>
(function() {{
  const root = document.documentElement;
  const themeBtn = document.getElementById('themeToggle');
  if (localStorage.getItem('radar-theme') === 'dark') {{
    root.setAttribute('data-theme', 'dark');
    themeBtn.textContent = '浅色模式';
  }}
  themeBtn.addEventListener('click', () => {{
    const next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    localStorage.setItem('radar-theme', next);
    themeBtn.textContent = next === 'dark' ? '浅色模式' : '深色模式';
  }});

  // Global Outline / Detail toggle
  const expandBtn = document.getElementById('expandAllBtn');
  let allExpanded = false;
  expandBtn.addEventListener('click', () => {{
    allExpanded = !allExpanded;
    document.querySelectorAll('details.card-details').forEach(d => {{ d.open = allExpanded; }});
    expandBtn.textContent = allExpanded ? '收起为大纲' : '展开全部详情';
  }});

  // Instant keyword filter
  const searchInput = document.getElementById('searchInput');
  const filterHint = document.getElementById('filterHint');
  const filterCards = Array.from(document.querySelectorAll('[data-search]'));
  searchInput.addEventListener('input', () => {{
    const q = searchInput.value.trim().toLowerCase();
    let shown = 0;
    filterCards.forEach(card => {{
      const hit = !q || (card.getAttribute('data-search') || '').includes(q);
      card.classList.toggle('hidden', !hit);
      if (hit) shown++;
    }});
    filterHint.textContent = q ? `匹配 ${{shown}} / ${{filterCards.length}} 条` : '';
  }});

  // Archive dropdown
  const sel = document.getElementById('archiveSelect');
  fetch('{archive_json_path}')
    .then(r => r.ok ? r.json() : [])
    .then(list => {{
      if (!Array.isArray(list)) return;
      sel.innerHTML = '<option value="">往期归档</option>';
      list.forEach(item => {{
        const opt = document.createElement('option');
        opt.value = '{archive_link_prefix}' + item.file;
        opt.textContent = item.date + (item.date === '{date_str}' ? '（当前）' : '');
        if (item.date === '{date_str}') opt.selected = true;
        sel.appendChild(opt);
      }});
    }})
    .catch(() => {{}});
  sel.addEventListener('change', () => {{
    if (sel.value) location.href = sel.value;
  }});
}})();
</script>
</body>
</html>
"""


def render(briefing: dict[str, Any]) -> dict[str, str]:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

    date_str = str(briefing.get("date_str") or "latest")

    latest_json_path = DOCS_DIR / "latest.json"
    latest_json_path.write_text(json.dumps(briefing, ensure_ascii=False, indent=2), encoding="utf-8")

    wechat_md = str(briefing.get("wechat_markdown") or "").strip()
    wechat_preview_path = DOCS_DIR / "wechat_preview.md"
    wechat_preview_path.write_text(wechat_md, encoding="utf-8")

    index_html_path = DOCS_DIR / "index.html"
    index_html_path.write_text(build_html(briefing, is_archive=False), encoding="utf-8")

    archive_file = f"{date_str}.html"
    archive_html_path = ARCHIVE_DIR / archive_file
    archive_html_path.write_text(build_html(briefing, is_archive=True), encoding="utf-8")

    archive_index_path = ARCHIVE_DIR / "index.json"
    entries: list[dict[str, str]] = []
    if archive_index_path.exists():
        try:
            entries = json.loads(archive_index_path.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    entries = [e for e in entries if e.get("date") != date_str]
    entries.insert(0, {"date": date_str, "file": archive_file})
    entries.sort(key=lambda e: e.get("date", ""), reverse=True)
    archive_index_path.write_text(json.dumps(entries[:60], ensure_ascii=False, indent=2), encoding="utf-8")

    # Persist sent URLs & normalized titles for cross-day deduplication (keep latest 10 dates)
    hist_path = DOCS_DIR / "sent_history.json"
    hist: dict[str, dict[str, list[str]]] = {}
    if hist_path.exists():
        try:
            loaded = json.loads(hist_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                hist = loaded
        except Exception:
            hist = {}

    def _norm_t(t: Any) -> str:
        s = re.sub(r"\s*[-|｜_—]\s*[^-|｜_—]{1,18}$", "", str(t or "")).strip()
        return re.sub(r"[\W_]+", "", s.lower())

    all_sent_items = (
        list((briefing.get("maritime") or {}).get("roro_auto") or [])
        + list((briefing.get("maritime") or {}).get("freight_carriers") or [])
        + list((briefing.get("verticals") or {}).get("finance") or [])
        + list((briefing.get("verticals") or {}).get("politics") or [])
        + list((briefing.get("verticals") or {}).get("ai_tech") or [])
        + list(briefing.get("bloggers") or [])
    )
    today_urls = sorted({str(x.get("url") or "").strip() for x in all_sent_items if str(x.get("url") or "").strip()})
    today_titles = sorted({_norm_t(x.get("title")) for x in all_sent_items if len(_norm_t(x.get("title"))) >= 8})
    hist[date_str] = {"urls": today_urls, "titles": today_titles}
    keep_dates = sorted(hist.keys(), reverse=True)[:10]
    trimmed_hist = {k: hist[k] for k in keep_dates}
    hist_path.write_text(json.dumps(trimmed_hist, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "index_html": str(index_html_path),
        "archive_html": str(archive_html_path),
        "latest_json": str(latest_json_path),
        "wechat_preview": str(wechat_preview_path),
        "sent_history": str(hist_path),
    }
