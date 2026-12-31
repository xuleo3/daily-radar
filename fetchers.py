"""Pure-stdlib data fetchers for maritime news, hot lists, verticals, and bloggers."""

from __future__ import annotations

import datetime as dt
import email.utils
import html
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

import config

CST = dt.timezone(dt.timedelta(hours=8))
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")


def _clean_text(raw: str | None, max_len: int = 240) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = WS_RE.sub(" ", text).strip()
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _http_get(url: str, extra_headers: dict[str, str] | None = None, timeout: int = config.REQUEST_TIMEOUT) -> bytes:
    headers = {"User-Agent": config.USER_AGENT}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _parse_date_cst(raw: str | None) -> tuple[str, float]:
    if not raw:
        return "", 0.0
    s = raw.strip()
    # Try RFC 2822 (RSS 2.0)
    try:
        parsed = email.utils.parsedate_to_datetime(s)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        cst_dt = parsed.astimezone(CST)
        return cst_dt.strftime("%Y-%m-%d %H:%M"), cst_dt.timestamp()
    except Exception:
        pass
    # Try ISO 8601 (Atom / YouTube)
    try:
        iso = s.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(iso)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        cst_dt = parsed.astimezone(CST)
        return cst_dt.strftime("%Y-%m-%d %H:%M"), cst_dt.timestamp()
    except Exception:
        pass
    return s[:16], 0.0


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def fetch_rss(url: str, source_name: str, limit: int = 10) -> list[dict[str, Any]]:
    raw_bytes = _http_get(url)
    root = ET.fromstring(raw_bytes)
    items: list[dict[str, Any]] = []

    root_name = _local_name(root.tag).lower()
    if root_name == "feed":
        # Atom feed (including YouTube RSS)
        entries = [el for el in root if _local_name(el.tag).lower() == "entry"]
        for entry in entries[:limit]:
            title = ""
            link = ""
            summary = ""
            pub_raw = ""
            for child in entry:
                ln = _local_name(child.tag).lower()
                if ln == "title":
                    title = _clean_text(child.text, 160)
                elif ln == "link":
                    href = child.attrib.get("href", "")
                    rel = child.attrib.get("rel", "alternate")
                    if href and (not link or rel == "alternate"):
                        link = href.strip()
                elif ln in ("summary", "content") and not summary:
                    summary = _clean_text(child.text, 2000)
                elif ln == "group" and not summary:
                    for sub in child:
                        if _local_name(sub.tag).lower() == "description" and sub.text:
                            summary = _clean_text(sub.text, 2000)
                            break
                elif ln in ("published", "updated") and not pub_raw:
                    pub_raw = (child.text or "").strip()
            pub_str, pub_ts = _parse_date_cst(pub_raw)
            if title:
                items.append(
                    {
                        "title": title,
                        "summary": summary,
                        "url": link,
                        "source": source_name,
                        "pub_date": pub_str[:10] if pub_str else "",
                        "pub_ts": pub_ts,
                    }
                )
    else:
        # RSS 2.0
        for item in root.iter():
            if _local_name(item.tag).lower() != "item":
                continue
            title = ""
            link = ""
            summary = ""
            pub_raw = ""
            item_source = source_name
            for child in item:
                ln = _local_name(child.tag).lower()
                if ln == "title":
                    title = _clean_text(child.text, 160)
                elif ln == "link":
                    link = (child.text or "").strip()
                elif ln == "encoded" and child.text:
                    summary = _clean_text(child.text, 2000)
                elif ln == "description" and not summary:
                    summary = _clean_text(child.text, 2000)
                elif ln in ("pubdate", "date") and not pub_raw:
                    pub_raw = (child.text or "").strip()
                elif ln == "source" and child.text:
                    sub_src = _clean_text(child.text, 40)
                    if sub_src:
                        item_source = sub_src
            pub_str, pub_ts = _parse_date_cst(pub_raw)
            if title:
                items.append(
                    {
                        "title": title,
                        "summary": summary,
                        "url": link,
                        "source": item_source,
                        "pub_date": pub_str[:10] if pub_str else "",
                        "pub_ts": pub_ts,
                    }
                )
            if len(items) >= limit:
                break
    return items


def fetch_douyin_hot() -> tuple[list[dict[str, str]], str]:
    cfg = config.HOTLIST_SOURCES["douyin"]
    limit = cfg["limit"]
    try:
        data = json.loads(_http_get(cfg["primary"]).decode("utf-8"))
        words = data.get("data", {}).get("word_list") or []
        items = []
        for w in words[:limit]:
            title = _clean_text(w.get("word"), 80)
            if not title:
                continue
            url = f"https://www.douyin.com/search/{urllib.parse.quote(title)}"
            hot = w.get("hot_value")
            note = f"热度 {round(hot/10000, 1)}万" if isinstance(hot, (int, float)) and hot > 0 else ""
            items.append({"title": title, "note": note, "url": url})
        if items:
            return items, "iesdouyin"
    except Exception:
        pass

    data = json.loads(_http_get(cfg["fallback"]).decode("utf-8"))
    raw_items = data.get("items") or []
    items = []
    for it in raw_items[:limit]:
        title = _clean_text(it.get("title"), 80)
        if not title:
            continue
        items.append({"title": title, "note": "", "url": it.get("url") or f"https://www.douyin.com/search/{urllib.parse.quote(title)}"})
    return items, "newsnow-douyin"


def fetch_weibo_hot() -> tuple[list[dict[str, str]], str]:
    cfg = config.HOTLIST_SOURCES["weibo"]
    limit = cfg["limit"]
    try:
        raw = _http_get(cfg["primary"], extra_headers={"Referer": "https://weibo.com/"}).decode("utf-8")
        data = json.loads(raw)
        realtime = data.get("data", {}).get("realtime") or []
        items = []
        for w in realtime:
            if w.get("is_ad"):
                continue
            word = _clean_text(w.get("word") or w.get("note"), 80)
            if not word:
                continue
            url = f"https://s.weibo.com/weibo?q={urllib.parse.quote(word)}"
            num = w.get("num")
            label = w.get("label_name") or ""
            note = f"{label} " if label else ""
            if isinstance(num, (int, float)) and num > 0:
                note += f"{round(num/10000, 1)}万"
            items.append({"title": word, "note": note.strip(), "url": url})
            if len(items) >= limit:
                break
        if items:
            return items, "weibo-ajax"
    except Exception:
        pass

    data = json.loads(_http_get(cfg["fallback"]).decode("utf-8"))
    raw_items = data.get("items") or []
    items = []
    for it in raw_items[:limit]:
        title = _clean_text(it.get("title"), 80)
        if not title:
            continue
        items.append({"title": title, "note": "", "url": it.get("url") or f"https://s.weibo.com/weibo?q={urllib.parse.quote(title)}"})
    return items, "newsnow-weibo"


def fetch_wscn_lives() -> list[dict[str, Any]]:
    cfg = config.VERTICAL_FEEDS["wscn_lives"]
    data = json.loads(_http_get(cfg["url"]).decode("utf-8"))
    raw_items = data.get("data", {}).get("items") or []
    items = []
    for it in raw_items:
        content = _clean_text(it.get("content_text") or it.get("content"), 450)
        if not content:
            continue
        title = _clean_text(it.get("title"), 100) or content[:60]
        ts = it.get("display_time") or 0
        pub_date = dt.datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d") if ts else ""
        uri = it.get("uri") or "https://wallstreetcn.com/live/global"
        items.append(
            {
                "title": title,
                "summary": content,
                "url": uri,
                "source": cfg["name"],
                "pub_date": pub_date,
                "pub_ts": float(ts),
            }
        )
    return items


def fetch_wscn_articles() -> list[dict[str, Any]]:
    cfg = config.VERTICAL_FEEDS["wscn_articles"]
    data = json.loads(_http_get(cfg["url"]).decode("utf-8"))
    raw_items = data.get("data", {}).get("items") or []
    items = []
    for it in raw_items:
        res = it.get("resource") or {}
        title = _clean_text(res.get("title"), 120)
        if not title:
            continue
        summary = _clean_text(res.get("content_short") or res.get("content_text") or res.get("subtitle") or title, 600)
        ts = res.get("display_time") or 0
        pub_date = dt.datetime.fromtimestamp(ts, tz=CST).strftime("%Y-%m-%d") if ts else ""
        uri = res.get("uri") or "https://wallstreetcn.com/news/global"
        items.append(
            {
                "title": title,
                "summary": summary,
                "url": uri,
                "source": cfg["name"],
                "pub_date": pub_date,
                "pub_ts": float(ts),
            }
        )
    return items


def fetch_newsnow(source_id: str, source_name: str, limit: int = 18) -> list[dict[str, Any]]:
    url = f"https://newsnow.busiyi.world/api/s?id={urllib.parse.quote(source_id)}"
    data = json.loads(_http_get(url).decode("utf-8"))
    raw_items = data.get("items") or []
    items = []
    today = dt.datetime.now(CST).strftime("%Y-%m-%d")
    for it in raw_items[:limit]:
        title = _clean_text(it.get("title"), 180)
        if not title:
            continue
        extra = it.get("extra") or {}
        hover = _clean_text(extra.get("hover") if isinstance(extra, dict) else "", 400)
        item_url = it.get("url") or ""
        items.append(
            {
                "title": title,
                "summary": hover or title,
                "url": item_url,
                "source": source_name,
                "pub_date": today,
                "pub_ts": 0.0,
            }
        )
    return items


def _format_duration(seconds: int | float | None) -> str:
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return ""
    s = int(seconds)
    if s < 60:
        return f"{s}秒"
    mins = round(s / 60)
    if mins < 60:
        return f"{mins}分钟"
    hrs, rem = divmod(s, 3600)
    return f"{hrs}小时{rem // 60}分"


def _format_play(views: int | float | None) -> str:
    if not isinstance(views, (int, float)) or views <= 0:
        return ""
    if views >= 10000:
        return f"{views / 10000:.1f}万播放"
    return f"{int(views)}播放"


def _enrich_bili_video(item: dict[str, Any], headers: dict[str, str]) -> bool:
    bvid = item.get("bvid", "")
    if not bvid:
        return False
    bili_headers = {
        "Cookie": headers.get("Cookie", "buvid3=infoc"),
        "Referer": f"https://www.bilibili.com/video/{bvid}",
    }
    ok = False
    aid = 0
    try:
        d = json.loads(
            _http_get(
                f"https://api.bilibili.com/x/web-interface/view/detail?bvid={bvid}",
                extra_headers=bili_headers,
            ).decode("utf-8")
        )
        if d.get("code") == 0:
            data = d.get("data") or {}
            view = data.get("View") or {}
            aid = int(view.get("aid") or 0)
            full_desc = _clean_text(view.get("desc"), 500)
            if full_desc and full_desc != "-":
                item["description"] = full_desc
            dyn_text = _clean_text(view.get("dynamic"), 160)
            if dyn_text and dyn_text not in item.get("description", ""):
                item["description"] = f"{item.get('description', '')} {dyn_text}".strip()[:500]
            item["cid"] = int(view.get("cid") or 0)
            item["duration_sec"] = int(view.get("duration") or 0)
            item["duration_str"] = _format_duration(view.get("duration"))
            stat_view = (view.get("stat") or {}).get("view") or item.get("play") or 0
            item["play_str"] = _format_play(stat_view)
            tags = [
                _clean_text(t.get("tag_name"), 20)
                for t in (data.get("Tags") or [])[:6]
                if t.get("tag_name")
            ]
            item["tags"] = tags
            ok = True
    except Exception:
        pass

    if aid:
        try:
            r = json.loads(
                _http_get(
                    f"https://api.bilibili.com/x/v2/reply?type=1&oid={aid}&sort=2&ps=8",
                    extra_headers=bili_headers,
                ).decode("utf-8")
            )
            if r.get("code") == 0:
                rdata = r.get("data") or {}
                top_r = (rdata.get("upper") or {}).get("top")
                if top_r:
                    pinned_msg = _clean_text((top_r.get("content") or {}).get("message"), 180)
                    if len(pinned_msg) >= 12:
                        item["pinned_comment"] = pinned_msg
                hot_comments: list[str] = []
                for rep in rdata.get("replies") or []:
                    msg = _clean_text((rep.get("content") or {}).get("message"), 160)
                    if len(msg) >= 15:
                        hot_comments.append(msg)
                    if len(hot_comments) >= 4:
                        break
                if hot_comments:
                    item["hot_comments"] = hot_comments
        except Exception:
            pass
    return ok


def fetch_bili_bloggers(bloggers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    headers = {
        "Cookie": "buvid3=infoc",
        "Referer": "https://search.bilibili.com/",
    }
    now_ts = time.time()
    cutoff_ts = now_ts - config.BLOGGER_RECENT_HOURS * 3600
    collected: list[dict[str, Any]] = []
    ok_count = 0
    err_count = 0

    for b in bloggers:
        name = b["name"]
        mid = b["mid"]
        category = b["category"]
        url = (
            "https://api.bilibili.com/x/web-interface/search/type"
            f"?search_type=video&keyword={urllib.parse.quote(name)}&order=pubdate&page=1"
        )
        try:
            data = json.loads(_http_get(url, extra_headers=headers).decode("utf-8"))
            if data.get("code") != 0:
                err_count += 1
                time.sleep(config.BILIBILI_SLEEP_SEC)
                continue
            results = data.get("data", {}).get("result") or []
            matched = [v for v in results if int(v.get("mid") or 0) == mid]
            matched.sort(key=lambda v: int(v.get("pubdate") or 0), reverse=True)
            recent = [v for v in matched if int(v.get("pubdate") or 0) >= cutoff_ts]
            chosen = recent[: config.MAX_VIDEOS_PER_BLOGGER]
            for v in chosen:
                pub_ts = int(v.get("pubdate") or 0)
                pub_date = dt.datetime.fromtimestamp(pub_ts, tz=CST).strftime("%Y-%m-%d") if pub_ts else ""
                bvid = v.get("bvid", "")
                title = _clean_text(v.get("title"), 120)
                desc = _clean_text(v.get("description"), 320)
                play = v.get("play", 0)
                if not title:
                    continue
                collected.append(
                    {
                        "name": name,
                        "category": category,
                        "platform": "B站",
                        "bvid": bvid,
                        "title": title,
                        "description": desc,
                        "pub_date": pub_date,
                        "pub_ts": pub_ts,
                        "is_recent_24h": True,
                        "is_recent_72h": True,
                        "play": play,
                        "play_str": _format_play(play),
                        "cid": 0,
                        "duration_sec": 0,
                        "duration_str": "",
                        "tags": [],
                        "pinned_comment": "",
                        "hot_comments": [],
                        "url": f"https://www.bilibili.com/video/{bvid}" if bvid else f"https://space.bilibili.com/{mid}",
                    }
                )
            ok_count += 1
        except Exception:
            err_count += 1
        time.sleep(config.BILIBILI_SLEEP_SEC)

    collected.sort(key=lambda x: x.get("pub_ts", 0), reverse=True)

    # Enrich ALL kept 24h Bilibili videos (cid, duration, desc, tags, pinned, hot comments)
    for item in collected:
        _enrich_bili_video(item, headers)
        time.sleep(0.12)

    return collected, ok_count, err_count


def _norm_title(title: str) -> str:
    t = re.sub(r"\s*[-|｜_—]\s*[^-|｜_—]{1,18}$", "", title or "").strip()
    t = re.sub(r"[\W_]+", "", t.lower())
    return t


def load_prior_sent_history(today_str: str) -> tuple[set[str], set[str]]:
    """Load sent URLs and normalized titles from dates strictly prior to today_str."""
    hist_path = pathlib.Path(__file__).resolve().parent / "docs" / "sent_history.json"
    if not hist_path.exists():
        return set(), set()
    try:
        data = json.loads(hist_path.read_text(encoding="utf-8"))
    except Exception:
        return set(), set()
    if not isinstance(data, dict):
        return set(), set()
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    for d_key, entry in data.items():
        if not isinstance(d_key, str) or d_key >= today_str or not isinstance(entry, dict):
            continue
        for u in entry.get("urls") or []:
            if isinstance(u, str) and u.strip():
                seen_urls.add(u.strip())
        for t in entry.get("titles") or []:
            if isinstance(t, str) and len(t.strip()) >= 8:
                seen_titles.add(t.strip())
    return seen_urls, seen_titles


def _is_already_sent(item: dict[str, Any], prior_urls: set[str], prior_titles: set[str]) -> bool:
    u = str(item.get("url") or "").strip()
    if u and u in prior_urls:
        return True
    nt = _norm_title(str(item.get("title") or ""))
    if len(nt) >= 8 and nt in prior_titles:
        return True
    return False


def fetch_web_bloggers(web_bloggers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    now_ts = time.time()
    cutoff_24h = now_ts - config.BLOGGER_RECENT_HOURS * 3600
    collected: list[dict[str, Any]] = []
    ok_count = 0
    err_count = 0

    for b in web_bloggers:
        name = b["name"]
        rss_url = config._google_news_rss(b["query"], zh=True)
        try:
            items = _fetch_rss_retry(rss_url, name, limit=15, retries=2)
        except Exception:
            err_count += 1
            continue

        items.sort(key=lambda x: float(x.get("pub_ts") or 0), reverse=True)
        seen_titles: set[str] = set()
        kept: list[dict[str, Any]] = []
        for it in items:
            pub_ts = int(it.get("pub_ts") or 0)
            if not pub_ts or pub_ts < cutoff_24h:
                continue
            raw_title = str(it.get("title") or "").strip()
            if "股票期权和价格" in raw_title or str(it.get("source") or "").lower() == "moomoo":
                continue
            nt = _norm_title(raw_title)
            if not raw_title or (nt and nt in seen_titles):
                continue
            seen_titles.add(nt)
            kept.append(
                {
                    "name": name,
                    "category": b.get("category", ""),
                    "platform": b.get("platform", "研报图文同步"),
                    "title": raw_title,
                    "description": it.get("summary", "") or raw_title,
                    "pub_date": it.get("pub_date", ""),
                    "pub_ts": pub_ts,
                    "is_recent_24h": True,
                    "is_recent_72h": True,
                    "play": 0,
                    "play_str": "",
                    "cid": 0,
                    "duration_sec": 0,
                    "duration_str": "",
                    "tags": [],
                    "pinned_comment": "",
                    "hot_comments": [],
                    "url": it.get("url", ""),
                }
            )
            if len(kept) >= config.MAX_VIDEOS_PER_BLOGGER:
                break
        collected.extend(kept)
        ok_count += 1
        time.sleep(0.3)

    return collected, ok_count, err_count


def fetch_youtube_bloggers(bloggers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    now_ts = time.time()
    cutoff_ts = now_ts - config.BLOGGER_RECENT_HOURS * 3600
    collected: list[dict[str, Any]] = []
    ok_count = 0
    err_count = 0
    for b in bloggers:
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={b['channel_id']}"
        items = None
        for attempt in range(2):
            try:
                items = fetch_rss(url, b["name"], limit=5)
                break
            except Exception:
                if attempt == 0:
                    time.sleep(1.0)
        if items is None:
            err_count += 1
            continue
        recent = [x for x in items if x.get("pub_ts", 0) >= cutoff_ts]
        chosen = recent[: config.MAX_VIDEOS_PER_BLOGGER]
        for it in chosen:
            collected.append(
                {
                    "name": b["name"],
                    "category": b["category"],
                    "platform": "YouTube",
                    "title": it["title"],
                    "description": it.get("summary", ""),
                    "pub_date": it.get("pub_date", ""),
                    "pub_ts": int(it.get("pub_ts", 0)),
                    "is_recent_24h": True,
                    "is_recent_72h": True,
                        "play": 0,
                        "play_str": "",
                        "cid": 0,
                        "duration_sec": 0,
                        "duration_str": "",
                        "tags": [],
                        "pinned_comment": "",
                        "hot_comments": [],
                        "url": it["url"],
                }
            )
        ok_count += 1
    return collected, ok_count, err_count


_P_TAG_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def _fetch_article_body(url: str, max_chars: int = 1400) -> str:
    if not url or not url.startswith(("http://", "https://")) or "news.google.com" in url:
        return ""
    try:
        raw_html = _http_get(url, timeout=8).decode("utf-8", errors="ignore")
    except Exception:
        return ""
    cleaned_html = _SCRIPT_STYLE_RE.sub(" ", raw_html)
    paras: list[str] = []
    total = 0
    for m in _P_TAG_RE.finditer(cleaned_html):
        p = _clean_text(m.group(1), 400)
        if len(p) < 25:
            continue
        paras.append(p)
        total += len(p)
        if total >= max_chars:
            break
    joined = " ".join(paras).strip()
    return joined[:max_chars] if joined else ""


def _fetch_rss_retry(url: str, source_name: str, limit: int = 10, retries: int = 2) -> list[dict[str, Any]]:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            return fetch_rss(url, source_name, limit=limit)
        except Exception as e:
            last_err = e
            if attempt + 1 < retries:
                time.sleep(1.5)
    raise last_err if last_err else RuntimeError("RSS fetch failed")


def collect_all() -> dict[str, Any]:
    now_cst = dt.datetime.now(CST)
    date_str = now_cst.strftime("%Y-%m-%d")
    now_ts = time.time()
    news_cutoff = now_ts - config.NEWS_RECENT_HOURS * 3600
    maritime_fallback_cutoff = now_ts - 48 * 3600
    prior_urls, prior_titles = load_prior_sent_history(date_str)
    status: list[str] = [f"OK dedup_prior_history: urls={len(prior_urls)} titles={len(prior_titles)}"]

    # 1. Maritime feeds
    maritime_items: list[dict[str, Any]] = []
    maritime_ok = 0
    for feed in config.MARITIME_FEEDS:
        try:
            rows = _fetch_rss_retry(feed["url"], feed["name"], limit=feed["limit"], retries=2)
            for r in rows:
                r["bucket"] = feed["bucket"]
            maritime_items.extend(rows)
            maritime_ok += 1
            status.append(f"OK maritime:{feed['name']}={len(rows)}")
        except Exception as e:
            status.append(f"FAIL maritime:{feed['name']} ({type(e).__name__})")
        time.sleep(0.4)

    # 2. Hot-lists (Douyin + Weibo only)
    hot_lists: dict[str, list[dict[str, str]]] = {"douyin": [], "weibo": []}
    for key, fn in (
        ("douyin", fetch_douyin_hot),
        ("weibo", fetch_weibo_hot),
    ):
        try:
            rows, via = fn()
            hot_lists[key] = rows
            status.append(f"OK hot:{key}[{via}]={len(rows)}")
        except Exception as e:
            status.append(f"FAIL hot:{key} ({type(e).__name__})")

    # 3. Vertical feeds
    vertical_finance: list[dict[str, Any]] = []
    vertical_politics: list[dict[str, Any]] = []
    vertical_ai: list[dict[str, Any]] = []

    try:
        rows = fetch_wscn_lives()
        vertical_finance.extend(rows)
        status.append(f"OK vertical:wscn_lives={len(rows)}")
    except Exception as e:
        status.append(f"FAIL vertical:wscn_lives ({type(e).__name__})")

    try:
        rows = fetch_wscn_articles()
        vertical_finance.extend(rows)
        status.append(f"OK vertical:wscn_articles={len(rows)}")
    except Exception as e:
        status.append(f"FAIL vertical:wscn_articles ({type(e).__name__})")

    for nn in config.VERTICAL_FEEDS["newsnow"]:
        try:
            rows = fetch_newsnow(nn["id"], nn["name"], limit=nn["limit"])
            if nn["category"] == "finance":
                vertical_finance.extend(rows)
            elif nn["category"] == "politics":
                vertical_politics.extend(rows)
            else:
                vertical_ai.extend(rows)
            status.append(f"OK vertical:{nn['name']}={len(rows)}")
        except Exception as e:
            status.append(f"FAIL vertical:{nn['name']} ({type(e).__name__})")
        time.sleep(0.25)

    for feed in config.VERTICAL_FEEDS["rss"]:
        try:
            rows = _fetch_rss_retry(feed["url"], feed["name"], limit=feed["limit"], retries=2)
            if feed["category"] == "ai_tech":
                vertical_ai.extend(rows)
            elif feed["category"] == "politics":
                vertical_politics.extend(rows)
            else:
                vertical_finance.extend(rows)
            status.append(f"OK vertical:{feed['name']}={len(rows)}")
        except Exception as e:
            status.append(f"FAIL vertical:{feed['name']} ({type(e).__name__})")
        time.sleep(0.3)

    # 3b. Cross-day dedup & 30h freshness filter (with 48h fallback ONLY if maritime sub-bucket < 6)
    maritime_fresh = [
        x for x in maritime_items
        if not _is_already_sent(x, prior_urls, prior_titles)
        and (float(x.get("pub_ts") or 0) == 0.0 or float(x.get("pub_ts") or 0) >= news_cutoff)
    ]
    maritime_48h = [
        x for x in maritime_items
        if not _is_already_sent(x, prior_urls, prior_titles)
        and (float(x.get("pub_ts") or 0) == 0.0 or float(x.get("pub_ts") or 0) >= maritime_fallback_cutoff)
    ]
    roro_30 = [x for x in maritime_fresh if x.get("bucket") == "roro_auto"]
    freight_30 = [x for x in maritime_fresh if x.get("bucket") in ("freight", "global")]
    final_roro = roro_30 if len(roro_30) >= 6 else [x for x in maritime_48h if x.get("bucket") == "roro_auto"]
    final_freight = freight_30 if len(freight_30) >= 6 else [x for x in maritime_48h if x.get("bucket") in ("freight", "global")]
    maritime_items = final_roro + final_freight

    def _filter_news(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            x for x in rows
            if not _is_already_sent(x, prior_urls, prior_titles)
            and (float(x.get("pub_ts") or 0) == 0.0 or float(x.get("pub_ts") or 0) >= news_cutoff)
        ]

    vertical_finance = _filter_news(vertical_finance)
    vertical_politics = _filter_news(vertical_politics)
    vertical_ai = _filter_news(vertical_ai)
    status.append(
        f"OK fresh_30h_after_dedup: maritime={len(maritime_items)} "
        f"(roro={len(final_roro)}, freight={len(final_freight)}) "
        f"fin={len(vertical_finance)} pol={len(vertical_politics)} ai={len(vertical_ai)}"
    )

    # 3c. Enrich up to 24 direct maritime/finance/politics/AI articles whose RSS snippet is short
    enriched_articles = 0
    for item in maritime_items + vertical_finance[:12] + vertical_politics[:12] + vertical_ai[:14]:
        if enriched_articles >= 24:
            break
        u = str(item.get("url") or "")
        if "news.google.com" in u or len(str(item.get("summary") or "")) >= 600:
            continue
        body = _fetch_article_body(u, max_chars=2400)
        if len(body) > len(str(item.get("summary") or "")) + 80:
            item["summary"] = body
            enriched_articles += 1
    status.append(f"OK enrich_articles={enriched_articles}")

    # 4. Bloggers (Bilibili -> YouTube -> Web synced mirrors, strict 26h window + cross-day dedup)
    bili_updates, bili_ok, bili_err = fetch_bili_bloggers(config.BILIBILI_BLOGGERS)
    status.append(f"OK bloggers:bilibili={bili_ok}/{len(config.BILIBILI_BLOGGERS)} (err={bili_err}, 24h_videos={len(bili_updates)})")

    yt_updates, yt_ok, yt_err = fetch_youtube_bloggers(config.YOUTUBE_BLOGGERS)
    status.append(f"OK bloggers:youtube={yt_ok}/{len(config.YOUTUBE_BLOGGERS)} (err={yt_err}, 24h_videos={len(yt_updates)})")

    web_updates, web_ok, web_err = fetch_web_bloggers(config.WEB_BLOGGERS)
    status.append(f"OK bloggers:web={web_ok}/{len(config.WEB_BLOGGERS)} (err={web_err}, 24h_items={len(web_updates)})")

    # Deduplicate same (blogger name, normalized title) & exclude anything already sent on prior days
    deduped_bloggers: list[dict[str, Any]] = []
    seen_b_keys: set[tuple[str, str]] = set()
    for item in bili_updates + yt_updates + web_updates:
        if _is_already_sent(item, prior_urls, prior_titles):
            continue
        key = (str(item.get("name") or ""), _norm_title(str(item.get("title") or "")))
        if key[1] and key in seen_b_keys:
            continue
        if key[1]:
            seen_b_keys.add(key)
        deduped_bloggers.append(item)

    all_blogger_updates = sorted(deduped_bloggers, key=lambda x: x.get("pub_ts", 0), reverse=True)
    status.append(f"OK bloggers_24h_after_dedup={len(all_blogger_updates)}")

    return {
        "generated_at": now_cst.strftime("%Y-%m-%d %H:%M CST"),
        "date_str": date_str,
        "maritime": maritime_items,
        "maritime_ok": maritime_ok,
        "verticals": {
            "finance": vertical_finance,
            "politics": vertical_politics,
            "ai_tech": vertical_ai,
        },
        "hot_lists": hot_lists,
        "bloggers": all_blogger_updates,
        "source_status": status,
    }
