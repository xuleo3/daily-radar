"""Notification sender: free Email SMTP (-> WeChat QQ Mail alert), plus optional PushPlus / ServerChan."""

from __future__ import annotations

import html
import json
import os
import smtplib
import urllib.parse
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _build_email_html(briefing: dict[str, Any], report_url: str) -> str:
    date_str = _esc(briefing.get("date_str", ""))
    headlines = "".join(f"<li style='margin:6px 0;'>{_esc(h)}</li>" for h in (briefing.get("headline_summary") or []))

    maritime = briefing.get("maritime") or {}
    maritime_all = (maritime.get("roro_auto") or []) + (maritime.get("freight_carriers") or [])
    maritime_rows = ""
    for item in maritime_all:
        detail_html = _esc(item.get("detail") or item.get("summary") or "").replace("\n", "<br>")
        maritime_rows += (
            f"<div style='margin:10px 0;padding:10px 12px;background:#f4f1ea;border-radius:8px;'>"
            f"<div style='font-weight:700;font-size:14px;margin-bottom:4px;'>{_esc(item.get('title'))}</div>"
            f"<div style='font-size:13px;line-height:1.65;color:#292524;'>{detail_html}</div></div>"
        )

    verticals = briefing.get("verticals") or {}
    vertical_rows = ""
    for label, key in (("💰 财经金融", "finance"), ("🌍 时政国际", "politics"), ("🤖 AI 科技", "ai_tech")):
        items = verticals.get(key) or []
        if not items:
            continue
        vertical_rows += f"<h3 style='margin:16px 0 6px;font-size:15px;'>{label}（{len(items)}条）</h3><ul style='padding-left:18px;margin:0;font-size:13.5px;line-height:1.6;'>"
        for it in items:
            vertical_rows += f"<li style='margin:6px 0;'><strong>{_esc(it.get('title'))}</strong> — {_esc(it.get('summary'))}</li>"
        vertical_rows += "</ul>"

    bloggers_all = briefing.get("bloggers") or []
    blogger_rows = ""
    for b in bloggers_all:
        detail_html = _esc(b.get("detail") or b.get("takeaway") or "").replace("\n", "<br>")
        fresh_tag = "🆕 " if b.get("is_recent_72h") else ""
        blogger_rows += (
            f"<div style='margin:10px 0;padding:10px 12px;background:#f4f1ea;border-radius:8px;'>"
            f"<div style='font-weight:700;font-size:14px;margin-bottom:4px;'>{fresh_tag}{_esc(b.get('name'))} · {_esc(b.get('title'))}</div>"
            f"<div style='font-size:13px;line-height:1.65;color:#292524;'>{detail_html}</div></div>"
        )

    cta = (
        f"<p style='margin:16px 0;'><a href='{_esc(report_url)}' "
        f"style='display:inline-block;background:#0f4c5c;color:#fff;padding:10px 18px;"
        f"border-radius:8px;text-decoration:none;font-weight:bold;'>打开网页版早报（支持关键词筛选与归档）↗</a></p>"
        if report_url
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><body style="font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;background:#f6f3ed;color:#1c1917;padding:14px;">
<div style="max-width:680px;margin:0 auto;background:#fffdf9;border:1px solid #e2dacb;border-radius:12px;padding:18px 20px;">
  <h2 style="margin:0 0 6px;color:#0f4c5c;">每日雷达早报 · {date_str}</h2>
  <p style="margin:0 0 12px;font-size:13px;color:#57534e;">海运滚装 · 财经 · 时政 · AI · 关注博主（免 VPN 直读完整版）</p>
  {cta}
  <h3 style="margin:14px 0 6px;font-size:15px;">⚡ 今日核心速览</h3>
  <ul style="padding-left:18px;margin:0;font-size:14px;line-height:1.6;">{headlines}</ul>
  <h3 style="margin:16px 0 6px;font-size:15px;">🚢 海运与滚装重点（{len(maritime_all)}条 · 深度解读）</h3>
  {maritime_rows}
  {vertical_rows}
  <h3 style="margin:16px 0 6px;font-size:15px;">🎬 关注博主动态（{len(bloggers_all)}条 · 近72h全量收录）</h3>
  {blogger_rows}
  {cta}
</div></body></html>"""


def _send_email(
    host: str,
    port: int,
    user: str,
    password: str,
    to_addr: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> None:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to_addr
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    recipients = [x.strip() for x in to_addr.split(",") if x.strip()]
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=25) as srv:
            srv.login(user, password)
            srv.sendmail(user, recipients, msg.as_string())
    else:
        with smtplib.SMTP(host, port, timeout=25) as srv:
            srv.starttls()
            srv.login(user, password)
            srv.sendmail(user, recipients, msg.as_string())


def _send_pushplus(token: str, title: str, content_md: str) -> dict[str, Any]:
    payload = json.dumps(
        {"token": token, "title": title, "content": content_md, "template": "markdown"},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://www.pushplus.plus/send",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _send_serverchan(sendkey: str, title: str, content_md: str) -> dict[str, Any]:
    url = f"https://sctapi.ftqq.com/{sendkey}.send"
    data = urllib.parse.urlencode({"title": title, "desp": content_md}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def notify(briefing: dict[str, Any]) -> None:
    date_str = briefing.get("date_str", "")
    title = f"每日雷达早报 · {date_str}"
    content = str(briefing.get("wechat_markdown") or "").strip()
    report_url = os.environ.get("REPORT_URL", "").strip()
    if report_url:
        content = (
            f"> 🔗 [点击打开完整图文版早报]({report_url})\n\n"
            + content
            + f"\n\n---\n📎 完整版网页（含深度解读展开与往期归档）：{report_url}"
        )

    email_host = os.environ.get("EMAIL_SMTP_HOST", "").strip()
    email_port = int(os.environ.get("EMAIL_SMTP_PORT", "465").strip() or "465")
    email_user = os.environ.get("EMAIL_USER", "").strip()
    email_pass = os.environ.get("EMAIL_PASS", "").strip()
    email_to = os.environ.get("EMAIL_TO", "").strip() or email_user

    pushplus_token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    serverchan_key = os.environ.get("SERVERCHAN_SENDKEY", "").strip()

    sent_any = False

    if email_host and email_user and email_pass and email_to:
        try:
            html_body = _build_email_html(briefing, report_url)
            _send_email(email_host, email_port, email_user, email_pass, email_to, title, content, html_body)
            print(f"[Email] OK -> sent via {email_host}:{email_port}")
            sent_any = True
        except Exception as e:
            print(f"[Email] failed: {type(e).__name__}")

    if pushplus_token:
        try:
            res = _send_pushplus(pushplus_token, title, content)
            print(f"[PushPlus] code={res.get('code')} msg={res.get('msg')}")
            sent_any = True
        except Exception as e:
            print(f"[PushPlus] failed: {type(e).__name__}")

    if serverchan_key:
        try:
            res = _send_serverchan(serverchan_key, title, content)
            print(f"[ServerChan] code={res.get('code')} message={res.get('message')}")
            sent_any = True
        except Exception as e:
            print(f"[ServerChan] failed: {type(e).__name__}")

    if not sent_any:
        print("Push skipped (no Email/PushPlus/ServerChan configured); web report ready at docs/index.html")
