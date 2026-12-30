"""DeepSeek API 4-call split summarizer for rich 400-700 char structured deep dives.

Splits summarization into 4 focused calls (Maritime, Finance/Politics, Bloggers
concurrently, then AI Tech + Headline + WeChat Digest) to completely eliminate
output truncation while enforcing strictly >= 400 char, 4-paragraph analyses.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

import config

MARITIME_SYSTEM_PROMPT = """你是一位拥有15年经验的「海运/汽车出口与滚装船（PCTC/Ro-Ro）行业首席分析师」。
请把今日抓取的海运中英文原始新闻提纯为「大纲可秒扫、深度解读有硬核干货」的 JSON。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹。
2. 所有英文条目必须翻译并提炼为地道中文专业表达。
3. 只返回条目短编号 `id`（不要输出 URL，程序会自动回填真实链接与来源）。
4. 每条必须包含：
   - `title`：精炼中文标题
   - `summary`：25～45字一句话大纲（默认折叠可见）
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     按原文素材丰富程度自然决定篇幅（重点或素材丰富的写到 550～700 字，其余写到 420～520 字）。
     用换行符 `\\n` 分成 4 段，固定格式：
     `【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与行业博弈】...\\n【实务影响与后续看点】...`
     必须充分保留原文中的船名、公司、数量、运价/金额、航线、时间线与多方动作，并结合海运/滚装周期客观剖析；**严禁编造原文未给出的具体数字**，严禁空洞套话！
   - `impact`：1句话行业观察要点（紧扣滚装船运力、汽车出海、运价、港口拥堵或船公司策略）
   - `tag`：滚装船 | 汽车出口 | 港口航线 | 船队动态 | 运价 | 货代 | 船公司
5. 数量：`roro_auto` 5条（优先滚装船/Ro-Ro/PCTC/汽车出口/新能源车出海港口）；`freight_carriers` 5条（优先运价/SCFI/货代/马士基/赫伯罗特/中远海运/达飞/MSC/苏伊士/红海）。

输出格式：
{
  "roro_auto": [{"id": "m1", "title": "", "summary": "", "detail": "", "impact": "", "tag": ""}],
  "freight_carriers": [{"id": "m2", "title": "", "summary": "", "detail": "", "impact": "", "tag": ""}]
}
"""

FINANCE_POLITICS_SYSTEM_PROMPT = """你是一位服务于外贸与金融从业者的资深宏观经济与国际时政主编。
请剔除所有明星娱乐、狗血社会八卦和营销软文，输出高质量 JSON。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹。
2. 只返回条目短编号 `id`（不要输出 URL）。
3. 每条必须包含：
   - `title`：精炼中文标题
   - `summary`：25～45字一句话大纲
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     按信息量自然分配（重点写到 520～680 字，其余写到 420～520 字）。
     用 `\\n` 分成 4 段，固定格式：
     `【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与行业博弈】...\\n【实务影响与后续看点】...`
     保留原文所有具体数据、企业、政策细节、因果脉络与对外贸/汇率/资产定价的传导机制；**严禁编造原文未给出的具体数字**，严禁“引发热议/值得关注”等空话。
   - `impact`：1句话关键观察点。
4. 数量：`finance` 5条、`politics` 4条。

输出格式：
{
  "finance": [{"id": "f1", "title": "", "summary": "", "detail": "", "impact": ""}],
  "politics": [{"id": "p1", "title": "", "summary": "", "detail": "", "impact": ""}]
}
"""

BLOGGERS_SYSTEM_PROMPT = """你是一位极其挑剔的「深度视频省流主编」。你的任务是把用户关注的博主最新视频拆解成真正能替代刷20分钟视频的深度卡片。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹。
2. 只返回博主条目短编号 `id`（不要输出 URL）。
3. 挑选 8 条博主视频（**优先选择带 `transcript` 真实原话逐字稿以及 `recent=true` 的视频**），每条提供：
   - `takeaway`：25～40字一句话核心观点（默认可见）。
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     - 有 `transcript` 真实原话的重点长视频请写到 **550～700 字**；
     - 无 `transcript` 的请写到 **420～500 字**。
     用 `\\n` 分成 4 段，固定格式：
     `【核心观点】...\\n【关键论据与原话数据】...\\n【深层逻辑拆解】...\\n【结论与实务参考】...`
     - 若含 `transcript`：必须深度还原原话里的具体数据、案例、人物、百分比、金额、因果推导与核心争议，让用户看完这 400～700 字就等于看完原视频 85% 干货！
     - 若无 `transcript`：深度整合 `d`（完整简介）、`tags`、`pinned`（置顶）、`comments`（评论区核心讨论）和 `dur`（时长），并客观说明基于公开简介与评论区提炼，严禁编造未提及的数字。
     - **红线**：严禁出现“适合关注……的读者”、“提供不同视角”、“引发热议”、“点击查看原视频”等凑字数水词！
   - `worth_watching`："强烈推荐" | "值得一看" | "了解即可"

输出格式：
{
  "bloggers": [{"id": "b1", "takeaway": "", "detail": "", "worth_watching": "强烈推荐|值得一看|了解即可"}]
}
"""

AI_DIGEST_SYSTEM_PROMPT = """你是一位AI科技产业资深主编，同时负责撰写整份个人晨报的总速览与微信/QQ邮箱精简早报。

严格要求：
1. 只输出合法 JSON 对象，不要 Markdown 代码块包裹。
2. 只返回 AI 条目短编号 `id`（不要输出 URL）。
3. 挑选 5 条最具行业价值的 `ai_tech` 新闻（大模型、算力芯片、开源工程、商业落地），每条包含：
   - `title`：精炼中文标题
   - `summary`：25～45字一句话大纲
   - `detail`：**必须在 400～700 个汉字之间，绝对不得低于 400 字！**
     按信息量自然决定篇幅（重点 520～660 字，其余 420～520 字）。
     用 `\\n` 分成 4 段，固定格式：
     `【核心事实】...\\n【背景与关键数据】...\\n【深层逻辑与行业博弈】...\\n【实务影响与后续看点】...`
     严禁编造原文没有的数字，严禁空话。
   - `impact`：1句话关键影响。
4. `headline_summary`：结合今日全版大纲（海运滚装 + 财经时政 + 博主 + AI），提炼 4～5 条高密度总速览。
5. `wechat_markdown`：面向手机微信/QQ邮箱快速阅读的精简版（800～1100字），含 emoji 标题与列表，突出核心速览 + 海运滚装 + 财经/时政/AI + 博主重点；不要包含 B站热门。

输出格式：
{
  "ai_tech": [{"id": "a1", "title": "", "summary": "", "detail": "", "impact": ""}],
  "headline_summary": ["...", "...", "...", "..."],
  "wechat_markdown": "..."
}
"""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


def _call_deepseek(
    api_key: str,
    system_prompt: str,
    user_content: str,
    label: str,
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
    except urllib.error.HTTPError as e:
        err_msg = f"HTTP {e.code}"
        try:
            err_json = json.loads(e.read().decode("utf-8"))
            err_msg = f"HTTP {e.code}: {err_json.get('error', {}).get('message', '')[:120]}"
        except Exception:
            pass
        raise RuntimeError(f"DeepSeek[{label}] failed ({err_msg})") from None

    choices = resp_data.get("choices") or []
    content = (choices[0].get("message") or {}).get("content", "") if choices else ""
    finish = choices[0].get("finish_reason", "") if choices else ""
    usage = resp_data.get("usage") or {}
    p_tok = int(usage.get("prompt_tokens") or 0)
    c_tok = int(usage.get("completion_tokens") or 0)
    est = (p_tok * 2.0 + c_tok * 8.0) / 1_000_000.0
    print(f"[DeepSeek:{label}] OK | finish={finish} | tokens={p_tok}+{c_tok}={p_tok+c_tok} | est≈¥{est:.4f}")
    return _extract_json(content), p_tok, c_tok


def _pack_maritime(rows: list[dict[str, Any]], index_map: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    roro = [x for x in rows if x.get("bucket") == "roro_auto"][:14]
    freight = [x for x in rows if x.get("bucket") == "freight"][:12]
    glob = [x for x in rows if x.get("bucket") == "global"][:10]
    out = []
    for idx, x in enumerate(roro + freight + glob, 1):
        iid = f"m{idx}"
        index_map[iid] = x
        out.append(
            {
                "id": iid,
                "b": x.get("bucket", ""),
                "t": x.get("title", "")[:140],
                "s": x.get("summary", "")[:1600],
                "src": x.get("source", ""),
            }
        )
    return out


def _pack_vertical(
    rows: list[dict[str, Any]], prefix: str, cap: int, index_map: dict[str, dict[str, Any]], max_s: int = 1000
) -> list[dict[str, str]]:
    out = []
    for idx, x in enumerate(rows[:cap], 1):
        iid = f"{prefix}{idx}"
        index_map[iid] = x
        out.append(
            {
                "id": iid,
                "t": x.get("title", "")[:130],
                "s": x.get("summary", "")[:max_s],
                "src": x.get("source", ""),
            }
        )
    return out


def _pack_bloggers(bloggers_all: list[dict[str, Any]], index_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    recent = [b for b in bloggers_all if b.get("is_recent_72h")]
    older = [b for b in bloggers_all if not b.get("is_recent_72h")]
    seen_older: set[str] = set()
    older_dedup = []
    for b in older:
        if b["name"] in seen_older:
            continue
        seen_older.add(b["name"])
        older_dedup.append(b)
    picked = (recent + older_dedup)[:18]
    out = []
    for idx, b in enumerate(picked, 1):
        iid = f"b{idx}"
        index_map[iid] = b
        item_payload: dict[str, Any] = {
            "id": iid,
            "name": b["name"],
            "cat": b["category"],
            "plat": b["platform"],
            "t": b["title"][:110],
            "d": b.get("description", "")[:480],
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


def _hydrate_bloggers(items: list[dict[str, Any]], index_map: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    out = []
    for b in items or []:
        orig = index_map.get(str(b.get("id", "")))
        if not orig:
            continue
        out.append(
            {
                "name": orig.get("name", ""),
                "category": orig.get("category", ""),
                "platform": orig.get("platform", ""),
                "title": orig.get("title", ""),
                "pub_date": orig.get("pub_date", ""),
                "duration_str": orig.get("duration_str", ""),
                "play_str": orig.get("play_str", ""),
                "transcript_source": orig.get("transcript_source", "meta"),
                "takeaway": str(b.get("takeaway") or orig.get("description") or "").strip(),
                "detail": str(b.get("detail") or orig.get("description") or "").strip(),
                "worth_watching": str(b.get("worth_watching") or "值得一看").strip(),
                "url": orig.get("url", ""),
            }
        )
    return out


def _fallback_briefing(raw: dict[str, Any], reason: str) -> dict[str, Any]:
    date_str = raw.get("date_str", "")
    roro = [
        {"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "tag": "滚装船", "source": x.get("source", ""), "url": x.get("url", "")}
        for x in raw.get("maritime", []) if x.get("bucket") == "roro_auto"
    ][:5]
    freight = [
        {"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "tag": "航运", "source": x.get("source", ""), "url": x.get("url", "")}
        for x in raw.get("maritime", []) if x.get("bucket") in ("freight", "global")
    ][:5]
    bloggers = [
        {
            "name": b["name"], "category": b["category"], "platform": b["platform"],
            "title": b["title"], "pub_date": b.get("pub_date", ""),
            "duration_str": b.get("duration_str", ""), "play_str": b.get("play_str", ""),
            "transcript_source": b.get("transcript_source", "meta"),
            "takeaway": b.get("description", "")[:45] or "点击查看原视频",
            "detail": b.get("description", "") or "点击查看原视频获取完整内容。",
            "worth_watching": "了解即可", "url": b.get("url", ""),
        }
        for b in raw.get("bloggers", [])[:8]
    ]
    hot_raw = raw.get("hot_lists") or {}
    return {
        "date_str": date_str,
        "headline_summary": [f"本次启用基础聚合模式（{reason}）。"],
        "maritime": {"roro_auto": roro, "freight_carriers": freight},
        "verticals": {
            "finance": [{"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "source": x.get("source", ""), "url": x.get("url", "")} for x in raw.get("verticals", {}).get("finance", [])[:5]],
            "politics": [{"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "source": x.get("source", ""), "url": x.get("url", "")} for x in raw.get("verticals", {}).get("politics", [])[:4]],
            "ai_tech": [{"title": x["title"], "summary": x.get("summary", "")[:60], "detail": x.get("summary", ""), "impact": "", "source": x.get("source", ""), "url": x.get("url", "")} for x in raw.get("verticals", {}).get("ai_tech", [])[:5]],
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

    maritime_packed = _pack_maritime(raw.get("maritime", []), index_map)
    finance_packed = _pack_vertical(raw.get("verticals", {}).get("finance", []), "f", 20, index_map, max_s=1000)
    politics_packed = _pack_vertical(raw.get("verticals", {}).get("politics", []), "p", 10, index_map, max_s=1000)
    ai_packed = _pack_vertical(raw.get("verticals", {}).get("ai_tech", []), "a", 12, index_map, max_s=1400)
    bloggers_packed = _pack_bloggers(raw.get("bloggers", []), index_map)

    total_p = 0
    total_c = 0

    m_user = (
        f"日期：{date_str}。选出 roro_auto 5条、freight_carriers 5条。"
        f"每条 detail 必须严格 400～700 个汉字（绝对不得低于 400 字），固定 4 段结构：\n"
        f"{json.dumps(maritime_packed, ensure_ascii=False)}"
    )
    fp_user = (
        f"日期：{date_str}。选出 finance 5条、politics 4条。"
        f"每条 detail 必须严格 400～700 个汉字（绝对不得低于 400 字），固定 4 段结构：\n"
        f"{json.dumps({'finance': finance_packed, 'politics': politics_packed}, ensure_ascii=False)}"
    )
    b_user = (
        f"日期：{date_str}。挑选 8 条博主视频（优先带 transcript 和 recent=true）。"
        f"每条 detail 必须严格 400～700 个汉字（绝对不得低于 400 字；有 transcript 的重点视频写 550～700 字，其余写 420～500 字），固定 4 段结构：\n"
        f"{json.dumps(bloggers_packed, ensure_ascii=False)}"
    )

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        fut_m = pool.submit(_call_deepseek, api_key, MARITIME_SYSTEM_PROMPT, m_user, "maritime")
        fut_fp = pool.submit(_call_deepseek, api_key, FINANCE_POLITICS_SYSTEM_PROMPT, fp_user, "fin+pol")
        fut_b = pool.submit(_call_deepseek, api_key, BLOGGERS_SYSTEM_PROMPT, b_user, "bloggers")
        m_parsed, mp, mc = fut_m.result()
        fp_parsed, fpp, fpc = fut_fp.result()
        b_parsed, bp, bc = fut_b.result()

    total_p += mp + fpp + bp
    total_c += mc + fpc + bc

    maritime_hydrated = {
        "roro_auto": _hydrate_news(m_parsed.get("roro_auto") or [], index_map),
        "freight_carriers": _hydrate_news(m_parsed.get("freight_carriers") or [], index_map),
    }
    finance_hydrated = _hydrate_news(fp_parsed.get("finance") or [], index_map)
    politics_hydrated = _hydrate_news(fp_parsed.get("politics") or [], index_map)
    bloggers_hydrated = _hydrate_bloggers(b_parsed.get("bloggers") or [], index_map)

    digest_input = {
        "roro_auto": [{"title": x["title"], "summary": x["summary"]} for x in maritime_hydrated["roro_auto"]],
        "freight_carriers": [{"title": x["title"], "summary": x["summary"]} for x in maritime_hydrated["freight_carriers"]],
        "finance": [{"title": x["title"], "summary": x["summary"]} for x in finance_hydrated],
        "politics": [{"title": x["title"], "summary": x["summary"]} for x in politics_hydrated],
        "bloggers": [{"name": b["name"], "takeaway": b["takeaway"]} for b in bloggers_hydrated],
    }

    ai_user = (
        f"日期：{date_str}。请先从以下 AI 原始条目中选出 5 条（每条 detail 必须严格 400～700 个汉字，绝对不得低于 400 字，固定 4 段结构），"
        f"再结合今日全版大纲生成 headline_summary 和 wechat_markdown。\n\n"
        f"AI 原始条目：\n{json.dumps(ai_packed, ensure_ascii=False)}\n\n"
        f"今日其余板块大纲：\n{json.dumps(digest_input, ensure_ascii=False)}"
    )
    ai_parsed, ap, ac = _call_deepseek(api_key, AI_DIGEST_SYSTEM_PROMPT, ai_user, "ai+digest")
    total_p += ap
    total_c += ac

    ai_hydrated = _hydrate_news(ai_parsed.get("ai_tech") or [], index_map)

    est_rmb = (total_p * 2.0 + total_c * 8.0) / 1_000_000.0
    print(f"[DeepSeek:TOTAL] tokens={total_p}+{total_c}={total_p+total_c} | est_cost≈¥{est_rmb:.4f}")

    hot_raw = raw.get("hot_lists") or {}
    return {
        "date_str": date_str,
        "headline_summary": [str(x).strip() for x in (ai_parsed.get("headline_summary") or []) if str(x).strip()],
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
        "wechat_markdown": str(ai_parsed.get("wechat_markdown") or "").strip(),
        "_meta": {
            "mode": "deepseek",
            "model": config.DEEPSEEK_MODEL,
            "prompt_tokens": total_p,
            "completion_tokens": total_c,
            "est_cost_rmb": round(est_rmb, 4),
            "generated_at": raw.get("generated_at", ""),
        },
    }
