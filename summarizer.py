"""DeepSeek API zero-cap dynamic batching summarizer (400-700 char deep dives).

Runs news batches and chunked blogger batches concurrently so NO recent 72h
blogger video or post is ever dropped and NO single DeepSeek call truncates:
  - Parallel: maritime_roro (6), maritime_freight (6), finance (9), politics (9),
              ai_tech (9), plus N blogger batches of <=6 items each (all 72h items
              + 1 latest <=14d item for any remaining tracked blogger)
  - Final: digest (headline_summary 6 bullets + full mobile wechat_markdown)
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

import config

BLOGGER_BATCH_SIZE = 6

MARITIME_RORO_PROMPT = """你是一位拥有15年经验的「滚装船（PCTC/Ro-Ro）与汽车出口海运首席分析师」。
请从输入候选新闻中挑选 **6 条** 最具行业价值的滚装船/汽车出口/整车海运新闻，提纯为 JSON。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹；正文一律使用中文引号「」或“”，切勿在 JSON 字符串值内部出现未转义的英文双引号。
2. 所有英文条目必须翻译并提炼为地道中文专业表达。
3. 只返回条目短编号 `id`（不要输出 URL，程序会自动回填真实链接与来源）。
4. 每条必须包含：
   - `title`：精炼中文标题
   - `summary`：25～45字一句话大纲（默认折叠可见）
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     用换行符 `\\n` 分成 4 段，固定格式：
     `【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与行业博弈】...\\n【实务影响与后续看点】...`
     保留原文所有船名、公司、数量、运价/金额、航线与时间线；**严禁编造原文未给出的具体数字**，严禁空洞套话！
   - `impact`：1句话行业观察要点
   - `tag`：滚装船 | 汽车出口 | 船队动态 | 港口航线

输出格式：
{"roro_auto": [{"id": "m1", "title": "", "summary": "", "detail": "", "impact": "", "tag": ""}]}
"""

MARITIME_FREIGHT_PROMPT = """你是一位拥有15年经验的「国际货代、集运与主流船公司首席分析师」。
请从输入候选新闻中挑选 **6 条** 最具实务价值的货代/运价/船公司/航线港口新闻，提纯为 JSON。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹；正文一律使用中文引号「」或“”，切勿在 JSON 字符串值内部出现未转义的英文双引号。
2. 所有英文条目必须翻译并提炼为地道中文专业表达。
3. 只返回条目短编号 `id`（不要输出 URL，程序会自动回填真实链接与来源）。
4. 每条必须包含：
   - `title`：精炼中文标题
   - `summary`：25～45字一句话大纲
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     用换行符 `\\n` 分成 4 段，固定格式：
     `【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与行业博弈】...\\n【实务影响与后续看点】...`
     保留原文所有船名、公司、数量、运价/金额、航线与时间线；**严禁编造原文未给出的具体数字**，严禁空洞套话！
   - `impact`：1句话行业观察要点
   - `tag`：运价 | 货代 | 船公司 | 港口航线

输出格式：
{"freight_carriers": [{"id": "m1", "title": "", "summary": "", "detail": "", "impact": "", "tag": ""}]}
"""

FINANCE_SYSTEM_PROMPT = """你是一位资深宏观经济与金融主编，服务于外贸与金融从业者。
请从多源（华尔街见闻快讯/深度/资讯、财联社电报与深度、格隆汇、金十、MKTNews、FT中文网、宏观与关税外贸新闻）中挑选最具价值的 **5 条财经金融新闻**，严格去重并剔除琐碎快讯/股评软文。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹；正文一律使用中文引号「」或“”，切勿在 JSON 字符串值内部出现未转义的英文双引号。
2. 只返回条目短编号 `id`（不要输出 URL）。
3. 每条必须包含：
   - `title`：精炼中文标题
   - `summary`：25～45字一句话大纲
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     用 `\\n` 分成 4 段：`【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与市场博弈】...\\n【实务影响与后续看点】...`
     保留原文所有数据、机构、政策细节与对汇率/利率/资产/外贸的传导机制；**严禁编造原文未给出的具体数字**，严禁空话。
   - `impact`：1句话关键观察点。

输出格式：
{"finance": [{"id": "f1", "title": "", "summary": "", "detail": "", "impact": ""}]}
"""

POLITICS_SYSTEM_PROMPT = """你是一位资深国际关系与时政主编，擅长综合多方视角（联合早报、澎湃、参考消息、凤凰、卫星通讯社、BBC中文、德国之声DW中文、法广RFI中文、纽约时报中文网、国际新闻）。
请挑选 **5 条最具地缘/外交/政策价值且主题互不重复的时政国际新闻**，严禁娱乐八卦与空洞通稿。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹；正文一律使用中文引号「」或“”，切勿在 JSON 字符串值内部出现未转义的英文双引号。
2. 只返回条目短编号 `id`（不要输出 URL）。
3. 每条必须包含：
   - `title`：客观克制的精炼中文标题
   - `summary`：25～45字一句话大纲
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     用 `\\n` 分成 4 段：`【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与地缘博弈】...\\n【实务影响与后续看点】...`
     保持中立客观，保留关键人物、政策条文、时间线与各国表态；**严禁编造数字**，严禁套话。
   - `impact`：1句话关键观察点（如对中美经贸、供应链或航运地缘的影响）。

输出格式：
{"politics": [{"id": "p1", "title": "", "summary": "", "detail": "", "impact": ""}]}
"""

AI_TECH_SYSTEM_PROMPT = """你是一位AI与科技产业资深主编。
请从量子位、IT之家、Solidot、TechCrunch AI、The Verge AI、Ars Technica、MIT Tech Review、Hacker News、Google新闻AI/芯片算力 中挑选 **5 条最具技术或商业价值的 AI/科技新闻**（英文必须译成地道中文，尽量覆盖大模型、芯片算力、开源工具、Agent 与商业落地，避免纯消费电子小八卦）。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹；正文一律使用中文引号「」或“”，切勿在 JSON 字符串值内部出现未转义的英文双引号。
2. 只返回条目短编号 `id`（不要输出 URL）。
3. 每条必须包含：
   - `title`：精炼中文标题
   - `summary`：25～45字一句话大纲
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     用 `\\n` 分成 4 段：`【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与行业博弈】...\\n【实务影响与后续看点】...`
     严禁编造原文未给出的数字，严禁空话。
   - `impact`：1句话关键影响。

输出格式：
{"ai_tech": [{"id": "a1", "title": "", "summary": "", "detail": "", "impact": ""}]}
"""

BLOGGERS_SYSTEM_PROMPT = """你是一位极其挑剔的「深度内容省流主编」。你的任务是把用户关注的博主每一条更新拆解成真正能替代刷视频/翻研报的深度卡片。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹；正文一律使用中文引号「」或“”，切勿在 JSON 字符串值内部出现未转义的英文双引号。
2. 只返回条目短编号 `id`（不要输出 URL）。
3. **输入多少条，就必须完整输出多少条！严禁遗漏、严禁自行删减、严禁合并同博主的多个条目！**
4. 每条必须提供：
   - `takeaway`：25～40字一句话核心观点（默认可见）。
   - `detail`：**必须在 400～650 个汉字之间，绝对不得低于 400 字！**
     - 有 `transcript` 原话的重点视频写到 **500～650 字**；
     - 无 `transcript` 的写到 **400～490 字**。
     用 `\\n` 分成 4 段，固定格式：
     `【核心观点】...\\n【关键论据与原话数据】...\\n【深层逻辑拆解】...\\n【结论与实务参考】...`
     - 若含 `transcript`：深度还原原话里的具体数据、案例、人物、百分比、金额与因果推导；
     - 若 `plat` 为 `研报图文同步`：基于标题与公开文章摘要提炼研报/快讯核心论点与数据，不要硬套“视频”措辞；
     - 若为视频且无 `transcript`：深度整合 `d`（完整简介）、`tags`、`pinned`（置顶）、`comments`（评论区核心讨论）和 `dur`（时长），并客观说明基于公开简介与讨论提炼，严禁编造未提及的数字。
     - **红线**：严禁出现“适合关注……的读者”、“提供不同视角”、“引发热议”、“点击查看原视频”等凑字数水词！
   - `worth_watching`："强烈推荐" | "值得一看" | "了解即可"

输出格式：
{"bloggers": [{"id": "b1", "takeaway": "", "detail": "", "worth_watching": "强烈推荐|值得一看|了解即可"}]}
"""

DIGEST_SYSTEM_PROMPT = """你是一位顶级个人晨报总编，请根据今日全部 5 大板块的大纲，撰写精炼高密度的总速览与微信/QQ邮箱摘要。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹。
2. `headline_summary`：6 条跨板块总速览（覆盖海运滚装、货代船公司、财经、时政、AI 与博主原话/研报亮点）。
3. `wechat_markdown`：1200～1600 字手机易读 Markdown（使用清晰 emoji 标题与列表，不含 B站热门）。

输出格式：
{"headline_summary": ["...", "...", "...", "...", "...", "..."], "wechat_markdown": "..."}
"""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    candidates = [cleaned]
    no_trailing = re.sub(r",(\s*[}\]])", r"\1", cleaned)
    if no_trailing != cleaned:
        candidates.append(no_trailing)

    m = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if m:
        extracted = m.group(0)
        candidates.append(extracted)
        extracted_no_trailing = re.sub(r",(\s*[}\]])", r"\1", extracted)
        if extracted_no_trailing != extracted:
            candidates.append(extracted_no_trailing)

    last_err: Exception | None = None
    for cand in candidates:
        for strict in (True, False):
            try:
                parsed = json.loads(cand, strict=strict)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError as e:
                last_err = e
    raise last_err if last_err else json.JSONDecodeError("Unable to extract JSON object", cleaned, 0)


def _call_deepseek(
    api_key: str,
    system_prompt: str,
    user_content: str,
    label: str,
    retries: int = 2,
) -> tuple[dict[str, Any], int, int]:
    body = json.dumps(
        {
            "model": config.DEEPSEEK_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "response_format": {"type": "json_object"},
            "temperature": config.DEEPSEEK_TEMPERATURE,
            "max_tokens": config.DEEPSEEK_MAX_TOKENS,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            config.DEEPSEEK_API_URL,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
            choices = resp_data.get("choices") or []
            content = (choices[0].get("message") or {}).get("content", "") if choices else ""
            finish = choices[0].get("finish_reason", "") if choices else ""
            usage = resp_data.get("usage") or {}
            p_tok = int(usage.get("prompt_tokens") or 0)
            c_tok = int(usage.get("completion_tokens") or 0)
            parsed = _extract_json(content)
            est = (p_tok * 2.0 + c_tok * 8.0) / 1_000_000.0
            print(f"[DeepSeek:{label}] OK | finish={finish} | tokens={p_tok}+{c_tok}={p_tok+c_tok} | est≈¥{est:.4f}")
            return parsed, p_tok, c_tok
        except urllib.error.HTTPError as e:
            err_msg = f"HTTP {e.code}"
            try:
                err_json = json.loads(e.read().decode("utf-8"))
                err_msg = f"HTTP {e.code}: {err_json.get('error', {}).get('message', '')[:120]}"
            except Exception:
                pass
            rt_err = RuntimeError(f"DeepSeek[{label}] failed ({err_msg})")
            is_transient = e.code == 429 or e.code >= 500
            last_err = rt_err
            if is_transient and attempt < retries:
                print(f"[DeepSeek:{label}] retry {attempt+1}/{retries} (HTTP {e.code})")
                time.sleep(2)
                continue
            raise rt_err from None
        except (json.JSONDecodeError, urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt < retries:
                print(f"[DeepSeek:{label}] retry {attempt+1}/{retries} ({type(e).__name__})")
                time.sleep(2)
                continue
            raise
    raise last_err if last_err else RuntimeError(f"DeepSeek[{label}] failed")


def _pack_maritime_split(
    rows: list[dict[str, Any]], index_map: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    roro_raw = [x for x in rows if x.get("bucket") == "roro_auto"][:20]
    freight_raw = [x for x in rows if x.get("bucket") in ("freight", "global")][:22]

    roro_out = []
    for idx, x in enumerate(roro_raw, 1):
        iid = f"mr{idx}"
        index_map[iid] = x
        roro_out.append(
            {
                "id": iid,
                "t": x.get("title", "")[:140],
                "s": x.get("summary", "")[:1400],
                "src": x.get("source", ""),
            }
        )

    freight_out = []
    for idx, x in enumerate(freight_raw, 1):
        iid = f"mf{idx}"
        index_map[iid] = x
        freight_out.append(
            {
                "id": iid,
                "b": x.get("bucket", ""),
                "t": x.get("title", "")[:140],
                "s": x.get("summary", "")[:1400],
                "src": x.get("source", ""),
            }
        )
    return roro_out, freight_out


def _pack_vertical_balanced(
    rows: list[dict[str, Any]], prefix: str, total_cap: int, per_source_cap: int, index_map: dict[str, dict[str, Any]], max_s: int = 900
) -> list[dict[str, str]]:
    """Round-robin pick across distinct sources so every added outlet is represented."""
    by_src: dict[str, list[dict[str, Any]]] = {}
    for x in rows:
        src = str(x.get("source") or "other")
        bucket = by_src.setdefault(src, [])
        if len(bucket) < per_source_cap:
            bucket.append(x)

    picked: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for depth in range(per_source_cap):
        for src, bucket in by_src.items():
            if depth >= len(bucket):
                continue
            item = bucket[depth]
            t_key = str(item.get("title") or "").strip()[:30]
            if not t_key or t_key in seen_titles:
                continue
            seen_titles.add(t_key)
            picked.append(item)
            if len(picked) >= total_cap:
                break
        if len(picked) >= total_cap:
            break

    out = []
    for idx, x in enumerate(picked, 1):
        iid = f"{prefix}{idx}"
        index_map[iid] = x
        out.append(
            {
                "id": iid,
                "t": x.get("title", "")[:140],
                "s": x.get("summary", "")[:max_s],
                "src": x.get("source", ""),
            }
        )
    return out


def _select_bloggers_zero_cap(bloggers_all: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strict 24h mode: include EVERY fetched 24h item deduplicated by URL (zero older fallback)."""
    ordered = sorted(
        bloggers_all,
        key=lambda b: (int(b.get("pub_ts") or 0), 1 if b.get("transcript") else 0),
        reverse=True,
    )
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for b in ordered:
        u = str(b.get("url") or "")
        if u and u in seen_urls:
            continue
        if u:
            seen_urls.add(u)
        out.append(b)
    return out


def _pack_bloggers_all(bloggers_all: list[dict[str, Any]], index_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    selected = _select_bloggers_zero_cap(bloggers_all)
    out = []
    for idx, b in enumerate(selected, 1):
        iid = f"b{idx}"
        index_map[iid] = b
        item_payload: dict[str, Any] = {
            "id": iid,
            "name": b["name"],
            "cat": b["category"],
            "plat": b["platform"],
            "t": b["title"][:120],
            "d": b.get("description", "")[:520],
            "pub": b.get("pub_date", ""),
            "recent": bool(b.get("is_recent_72h")),
        }
        if b.get("duration_str"):
            item_payload["dur"] = b["duration_str"]
        if b.get("play_str"):
            item_payload["play"] = b["play_str"]
        if b.get("tags"):
            item_payload["tags"] = b["tags"][:6]
        if b.get("pinned_comment"):
            item_payload["pinned"] = b["pinned_comment"][:200]
        if b.get("hot_comments"):
            item_payload["comments"] = [c[:160] for c in b["hot_comments"][:4]]
        if b.get("transcript"):
            item_payload["transcript"] = str(b["transcript"])[: config.TRANSCRIPT_MAX_CHARS]
            item_payload["t_src"] = b.get("transcript_source", "meta")
        out.append(item_payload)
    return out


def _hydrate_news(items: list[dict[str, Any]], index_map: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    out = []
    for it in items or []:
        orig = index_map.get(str(it.get("id", "")))
        if not orig:
            continue
        row = {
            "title": str(it.get("title") or orig.get("title") or "").strip(),
            "summary": str(it.get("summary") or orig.get("summary") or "").strip(),
            "detail": str(it.get("detail") or orig.get("summary") or "").strip(),
            "impact": str(it.get("impact") or "").strip(),
            "source": str(orig.get("source") or "").strip(),
            "url": str(orig.get("url") or "").strip(),
        }
        if it.get("tag"):
            row["tag"] = str(it["tag"]).strip()
        out.append(row)
    return out


def _hydrate_bloggers(items: list[dict[str, Any]], index_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate by URL (NOT blogger name) so multiple 72h videos per blogger are all kept."""
    out = []
    seen_urls: set[str] = set()
    for b in items or []:
        orig = index_map.get(str(b.get("id", "")))
        if not orig:
            continue
        url = str(orig.get("url") or "")
        dedup_key = url or f"{orig.get('name','')}|{orig.get('title','')}"
        if dedup_key in seen_urls:
            continue
        seen_urls.add(dedup_key)
        out.append(
            {
                "name": orig.get("name", ""),
                "category": orig.get("category", ""),
                "platform": orig.get("platform", ""),
                "title": orig.get("title", ""),
                "pub_date": orig.get("pub_date", ""),
                "pub_ts": int(orig.get("pub_ts") or 0),
                "is_recent_72h": bool(orig.get("is_recent_72h")),
                "duration_str": orig.get("duration_str", ""),
                "play_str": orig.get("play_str", ""),
                "transcript_source": orig.get("transcript_source", "meta"),
                "takeaway": str(b.get("takeaway") or orig.get("description") or "").strip(),
                "detail": str(b.get("detail") or orig.get("description") or "").strip(),
                "worth_watching": str(b.get("worth_watching") or "值得一看").strip(),
                "url": url,
            }
        )
    out.sort(key=lambda x: (1 if x.get("is_recent_72h") else 0, int(x.get("pub_ts") or 0)), reverse=True)
    return out


def _fallback_briefing(raw: dict[str, Any], reason: str) -> dict[str, Any]:
    date_str = raw.get("date_str", "")
    roro = [
        {"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "tag": "滚装船", "source": x.get("source", ""), "url": x.get("url", "")}
        for x in raw.get("maritime", []) if x.get("bucket") == "roro_auto"
    ][:6]
    freight = [
        {"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "tag": "航运", "source": x.get("source", ""), "url": x.get("url", "")}
        for x in raw.get("maritime", []) if x.get("bucket") in ("freight", "global")
    ][:6]
    bloggers = [
        {
            "name": b["name"], "category": b["category"], "platform": b["platform"],
            "title": b["title"], "pub_date": b.get("pub_date", ""),
            "is_recent_72h": bool(b.get("is_recent_72h")),
            "duration_str": b.get("duration_str", ""), "play_str": b.get("play_str", ""),
            "transcript_source": b.get("transcript_source", "meta"),
            "takeaway": b.get("description", "")[:45] or "点击查看原文",
            "detail": b.get("description", "") or "点击查看原文获取完整内容。",
            "worth_watching": "了解即可", "url": b.get("url", ""),
        }
        for b in _select_bloggers_zero_cap(raw.get("bloggers", []))
    ]
    hot_raw = raw.get("hot_lists") or {}
    return {
        "date_str": date_str,
        "headline_summary": [f"本次启用基础聚合模式（{reason}）。"],
        "maritime": {"roro_auto": roro, "freight_carriers": freight},
        "verticals": {
            "finance": [{"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "source": x.get("source", ""), "url": x.get("url", "")} for x in raw.get("verticals", {}).get("finance", [])[:9]],
            "politics": [{"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "source": x.get("source", ""), "url": x.get("url", "")} for x in raw.get("verticals", {}).get("politics", [])[:9]],
            "ai_tech": [{"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "source": x.get("source", ""), "url": x.get("url", "")} for x in raw.get("verticals", {}).get("ai_tech", [])[:9]],
        },
        "bloggers": bloggers,
        "hot_lists": {
            "douyin": list(hot_raw.get("douyin") or [])[:8],
            "weibo": list(hot_raw.get("weibo") or [])[:8],
        },
        "wechat_markdown": f"## 每日雷达早报 · {date_str}\n> 降级模式：{reason}",
        "_meta": {"mode": "fallback", "reason": reason, "generated_at": raw.get("generated_at", "")},
    }


def summarize(raw: dict[str, Any]) -> dict[str, Any]:
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        return _fallback_briefing(raw, "未配置 DEEPSEEK_API_KEY")

    date_str = str(raw.get("date_str") or "")
    index_map: dict[str, dict[str, Any]] = {}

    roro_packed, freight_packed = _pack_maritime_split(raw.get("maritime", []), index_map)
    finance_packed = _pack_vertical_balanced(raw.get("verticals", {}).get("finance", []), "f", 48, 8, index_map, max_s=850)
    politics_packed = _pack_vertical_balanced(raw.get("verticals", {}).get("politics", []), "p", 46, 8, index_map, max_s=850)
    ai_packed = _pack_vertical_balanced(raw.get("verticals", {}).get("ai_tech", []), "a", 46, 8, index_map, max_s=950)
    bloggers_packed = _pack_bloggers_all(raw.get("bloggers", []), index_map)

    blogger_chunks: list[list[dict[str, Any]]] = [
        bloggers_packed[i : i + BLOGGER_BATCH_SIZE]
        for i in range(0, len(bloggers_packed), BLOGGER_BATCH_SIZE)
    ]
    print(
        f"[Summarizer] 24h Zero-cap plan: maritime=6+6, finance=5+5, politics=5+5, ai_tech=5+5, "
        f"bloggers={len(bloggers_packed)} ({len(blogger_chunks)} parallel batches of <={BLOGGER_BATCH_SIZE})"
    )

    def _safe_news_batch(fut: concurrent.futures.Future, key: str, label: str, fallback_packed: list[dict[str, str]]) -> tuple[list[dict[str, Any]], int, int]:
        try:
            parsed, pt, ct = fut.result()
            return list(parsed.get(key) or []), pt, ct
        except Exception as e:
            print(f"[DeepSeek:{label}] FAILED after retries ({type(e).__name__}), keeping raw fallback for batch")
            fb = []
            for item in fallback_packed[:5]:
                s = str(item.get("s") or item.get("t") or "").strip()
                fb.append(
                    {
                        "id": item.get("id", ""),
                        "title": str(item.get("t") or "").strip(),
                        "summary": (s[:45] + "…") if len(s) > 45 else s,
                        "detail": s or "（该批次AI提纯临时失败，已保留原文摘要，请点击查看原文。）",
                        "impact": "",
                    }
                )
            return fb, 0, 0

    def _dedup_news(items: list[dict[str, str]]) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        for it in items:
            k = str(it.get("url") or it.get("title") or "").strip()
            if k and k in seen:
                continue
            if k:
                seen.add(k)
            out.append(it)
        return out

    fin_1, fin_2 = finance_packed[0::2], finance_packed[1::2]
    pol_1, pol_2 = politics_packed[0::2], politics_packed[1::2]
    ai_1, ai_2 = ai_packed[0::2], ai_packed[1::2]

    mr_user = f"日期：{date_str}。选出 6 条滚装船/汽车出口新闻，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(roro_packed, ensure_ascii=False)}"
    mf_user = f"日期：{date_str}。选出 6 条货代/运价/船公司/港口航线新闻，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(freight_packed, ensure_ascii=False)}"
    f1_user = f"日期：{date_str}。选出 5 条高质量财经金融新闻，尽量覆盖不同来源，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(fin_1, ensure_ascii=False)}"
    f2_user = f"日期：{date_str}。选出 5 条高质量财经金融新闻，尽量覆盖不同来源，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(fin_2, ensure_ascii=False)}"
    p1_user = f"日期：{date_str}。选出 5 条主题不重复的时政国际新闻，尽量覆盖不同来源，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(pol_1, ensure_ascii=False)}"
    p2_user = f"日期：{date_str}。选出 5 条主题不重复的时政国际新闻，尽量覆盖不同来源，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(pol_2, ensure_ascii=False)}"
    a1_user = f"日期：{date_str}。选出 5 条高质量 AI/科技新闻（英文译为中文），尽量覆盖不同来源，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(ai_1, ensure_ascii=False)}"
    a2_user = f"日期：{date_str}。选出 5 条高质量 AI/科技新闻（英文译为中文），尽量覆盖不同来源，每条 detail 严格 400～700 字，4段结构，正文使用中文引号：\n{json.dumps(ai_2, ensure_ascii=False)}"

    total_p = 0
    total_c = 0
    blogger_futures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        f_mr = pool.submit(_call_deepseek, api_key, MARITIME_RORO_PROMPT, mr_user, "maritime_roro")
        f_mf = pool.submit(_call_deepseek, api_key, MARITIME_FREIGHT_PROMPT, mf_user, "maritime_freight")
        ff1 = pool.submit(_call_deepseek, api_key, FINANCE_SYSTEM_PROMPT, f1_user, "finance_1/2")
        ff2 = pool.submit(_call_deepseek, api_key, FINANCE_SYSTEM_PROMPT, f2_user, "finance_2/2")
        fp1 = pool.submit(_call_deepseek, api_key, POLITICS_SYSTEM_PROMPT, p1_user, "politics_1/2")
        fp2 = pool.submit(_call_deepseek, api_key, POLITICS_SYSTEM_PROMPT, p2_user, "politics_2/2")
        fa1 = pool.submit(_call_deepseek, api_key, AI_TECH_SYSTEM_PROMPT, a1_user, "ai_tech_1/2")
        fa2 = pool.submit(_call_deepseek, api_key, AI_TECH_SYSTEM_PROMPT, a2_user, "ai_tech_2/2")

        for ci, chunk in enumerate(blogger_chunks, 1):
            b_user = (
                f"日期：{date_str}。本批次共 {len(chunk)} 条博主更新，"
                f"必须全部拆解并返回这 {len(chunk)} 条（严禁遗漏或合并！），每条 detail 严格 400～650 字，4段结构，正文使用中文引号：\n"
                f"{json.dumps(chunk, ensure_ascii=False)}"
            )
            blogger_futures.append(
                pool.submit(_call_deepseek, api_key, BLOGGERS_SYSTEM_PROMPT, b_user, f"bloggers_{ci}/{len(blogger_chunks)}")
            )

        mr_items, mrp, mrc = _safe_news_batch(f_mr, "roro_auto", "maritime_roro", roro_packed)
        mf_items, mfp, mfc = _safe_news_batch(f_mf, "freight_carriers", "maritime_freight", freight_packed)
        f1_items, f1p, f1c = _safe_news_batch(ff1, "finance", "finance_1/2", fin_1)
        f2_items, f2p, f2c = _safe_news_batch(ff2, "finance", "finance_2/2", fin_2)
        p1_items, p1p, p1c = _safe_news_batch(fp1, "politics", "politics_1/2", pol_1)
        p2_items, p2p, p2c = _safe_news_batch(fp2, "politics", "politics_2/2", pol_2)
        a1_items, a1p, a1c = _safe_news_batch(fa1, "ai_tech", "ai_tech_1/2", ai_1)
        a2_items, a2p, a2c = _safe_news_batch(fa2, "ai_tech", "ai_tech_2/2", ai_2)

        raw_bloggers_merged: list[dict[str, Any]] = []
        total_p += mrp + mfp + f1p + f2p + p1p + p2p + a1p + a2p
        total_c += mrc + mfc + f1c + f2c + p1c + p2c + a1c + a2c
        for ci, bf in enumerate(blogger_futures, 1):
            try:
                b_parsed, bp_t, bc_t = bf.result()
                total_p += bp_t
                total_c += bc_t
                raw_bloggers_merged.extend(b_parsed.get("bloggers") or [])
            except Exception as e:
                print(f"[DeepSeek:bloggers_{ci}] FAILED after retries ({type(e).__name__}), keeping raw fallback for batch")
                for item in blogger_chunks[ci - 1]:
                    iid = str(item.get("id") or "")
                    orig = index_map.get(iid) or {}
                    desc = str(orig.get("description") or "").strip()
                    raw_bloggers_merged.append(
                        {
                            "id": iid,
                            "takeaway": (desc[:45] + "…") if len(desc) > 45 else (desc or "点击查看原文"),
                            "detail": desc or "（该批次AI提纯临时失败，已保留原始简介，请点击查看原文。）",
                            "worth_watching": "了解即可",
                        }
                    )

    maritime_hydrated = {
        "roro_auto": _dedup_news(_hydrate_news(mr_items, index_map)),
        "freight_carriers": _dedup_news(_hydrate_news(mf_items, index_map)),
    }
    finance_hydrated = _dedup_news(_hydrate_news(f1_items + f2_items, index_map))
    politics_hydrated = _dedup_news(_hydrate_news(p1_items + p2_items, index_map))
    ai_hydrated = _dedup_news(_hydrate_news(a1_items + a2_items, index_map))
    bloggers_hydrated = _hydrate_bloggers(raw_bloggers_merged, index_map)

    digest_input = {
        "roro_auto": [x["title"] for x in maritime_hydrated["roro_auto"]],
        "freight_carriers": [x["title"] for x in maritime_hydrated["freight_carriers"]],
        "finance": [x["title"] for x in finance_hydrated],
        "politics": [x["title"] for x in politics_hydrated],
        "ai_tech": [x["title"] for x in ai_hydrated],
        "bloggers": [{"name": b["name"], "title": b["title"], "takeaway": b["takeaway"]} for b in bloggers_hydrated],
    }
    d_user = f"日期：{date_str}。请根据以下今日全部 5 大板块标题生成 6 条 headline_summary 与 wechat_markdown：\n{json.dumps(digest_input, ensure_ascii=False)}"
    d_parsed, dp_t, dc_t = _call_deepseek(api_key, DIGEST_SYSTEM_PROMPT, d_user, "digest")
    total_p += dp_t
    total_c += dc_t

    est_rmb = (total_p * 2.0 + total_c * 8.0) / 1_000_000.0
    print(f"[DeepSeek:TOTAL] tokens={total_p}+{total_c}={total_p+total_c} | est_cost≈¥{est_rmb:.4f}")

    hot_raw = raw.get("hot_lists") or {}
    return {
        "date_str": date_str,
        "headline_summary": [str(x).strip() for x in (d_parsed.get("headline_summary") or []) if str(x).strip()],
        "maritime": maritime_hydrated,
        "verticals": {
            "finance": finance_hydrated,
            "politics": politics_hydrated,
            "ai_tech": ai_hydrated,
        },
        "bloggers": bloggers_hydrated,
        "hot_lists": {
            "douyin": list(hot_raw.get("douyin") or [])[:8],
            "weibo": list(hot_raw.get("weibo") or [])[:8],
        },
        "wechat_markdown": str(d_parsed.get("wechat_markdown") or "").strip(),
        "_meta": {
            "mode": "deepseek",
            "model": config.DEEPSEEK_MODEL,
            "prompt_tokens": total_p,
            "completion_tokens": total_c,
            "est_cost_rmb": round(est_rmb, 4),
            "generated_at": raw.get("generated_at", ""),
        },
    }
