"""3-tier cascading video transcript pipeline.

- YouTube: native captions (yt-dlp, no login) -> Route A ASR -> metadata
- Bilibili: Route A (yt-dlp audio + free Groq/SiliconFlow ASR)
            -> Route B (Bilibili official CC/AI subtitles via BILI_SESSDATA)
            -> metadata (desc + tags + pinned + hot comments)

No secrets are ever printed or logged.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import uuid
from typing import Any

import config

_VTT_TIME_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}\s*-->")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_WBI_MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]
_wbi_cache: str | None = None
_wbi_lock = threading.Lock()

_SUPPORTED_AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".ogg", ".webm", ".mp4", ".flac"}


def _compress_transcript(text: str, max_chars: int = config.TRANSCRIPT_MAX_CHARS) -> str:
    cleaned = _WS_RE.sub(" ", text or "").strip()
    if len(cleaned) <= max_chars:
        return cleaned
    head_len = int(max_chars * 0.45)
    mid_len = int(max_chars * 0.30)
    tail_len = max_chars - head_len - mid_len - 10
    mid_start = max(head_len, (len(cleaned) - mid_len) // 2)
    return (
        f"{cleaned[:head_len].strip()}\n……\n"
        f"{cleaned[mid_start : mid_start + mid_len].strip()}\n……\n"
        f"{cleaned[-tail_len:].strip()}"
    )


def _parse_vtt(vtt_text: str) -> str:
    lines: list[str] = []
    prev = ""
    for raw in vtt_text.splitlines():
        s = raw.strip()
        if not s or s.startswith(("WEBVTT", "Kind:", "Language:", "NOTE", "STYLE")):
            continue
        if _VTT_TIME_RE.match(s) or s.isdigit():
            continue
        s = _HTML_TAG_RE.sub("", s).strip()
        if not s or s == prev:
            continue
        lines.append(s)
        prev = s
    return _compress_transcript(" ".join(lines))


def _fetch_youtube_subs(url: str) -> str:
    yt_dlp = shutil.which("yt-dlp")
    if not yt_dlp or not url:
        return ""
    with tempfile.TemporaryDirectory(prefix="radar_yt_") as tmp:
        tmpdir = pathlib.Path(tmp)
        cmd = [
            yt_dlp,
            "--no-playlist",
            "--skip-download",
            "--write-auto-subs",
            "--write-subs",
            "--sub-langs", "zh-Hans,zh-CN,zh,zh-Hant,en",
            "--sub-format", "vtt",
            "-o", str(tmpdir / "sub"),
            url,
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45, check=False)
        except Exception:
            return ""
        vtts = sorted(tmpdir.glob("*.vtt"))
        if not vtts:
            return ""
        # Prefer Simplified Chinese > Chinese > Traditional Chinese > English
        def _rank(p: pathlib.Path) -> int:
            n = p.name.lower()
            if "zh-hans" in n or "zh-cn" in n:
                return 0
            if ".zh." in n or "zh-hant" in n or "zh-tw" in n:
                return 1
            return 2
        best = sorted(vtts, key=_rank)[0]
        try:
            return _parse_vtt(best.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            return ""


def _download_audio(url: str, tmpdir: pathlib.Path) -> tuple[pathlib.Path | None, str]:
    yt_dlp = shutil.which("yt-dlp")
    if not yt_dlp or not url:
        return None, "no_ytdlp"
    cmd = [
        yt_dlp,
        "--no-playlist",
        "--socket-timeout", "15",
        "--retries", "1",
        "--user-agent", config.USER_AGENT,
    ]
    if "bilibili.com" in url:
        cmd.extend(["--add-headers", "Referer:https://www.bilibili.com/"])
    cmd.extend([
        "-f", "ba[ext=m4a][filesize<24M]/ba[filesize<24M]/worstaudio[filesize<24M]/worstaudio/ba/worst",
        "-o", str(tmpdir / "audio.%(ext)s"),
        url,
    ])
    last_err = "audio_dl_failed"
    try:
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=65, check=False)
        if proc.stderr:
            err_lines = [ln.strip() for ln in proc.stderr.decode("utf-8", errors="ignore").splitlines() if ln.strip()]
            if err_lines:
                snippet = err_lines[-1][:90]
                if "412" in snippet:
                    last_err = "bili_412"
                elif "403" in snippet:
                    last_err = "http_403"
                else:
                    last_err = f"dl_err:{snippet[:45]}"
    except subprocess.TimeoutExpired:
        last_err = "dl_timeout"
    except Exception as e:
        last_err = f"dl_exc:{type(e).__name__}"
    candidates = [p for p in tmpdir.glob("audio.*") if p.is_file() and p.stat().st_size > 1024]
    if not candidates:
        return None, last_err
    audio_path = candidates[0]
    size_mb = audio_path.stat().st_size / (1024 * 1024)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and (size_mb > 14 or audio_path.suffix.lower() not in _SUPPORTED_AUDIO_EXTS):
        out_mp3 = tmpdir / "audio_small.mp3"
        ff_cmd = [
            ffmpeg, "-y", "-i", str(audio_path),
            "-ac", "1", "-ar", "16000", "-b:a", "32k",
            str(out_mp3),
        ]
        try:
            subprocess.run(ff_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, check=False)
            if out_mp3.exists() and out_mp3.stat().st_size > 1024:
                audio_path = out_mp3
                size_mb = audio_path.stat().st_size / (1024 * 1024)
        except Exception:
            pass
    if size_mb > 24.5:
        return None, "audio_too_large"
    return audio_path, ""


def _post_asr_multipart(
    endpoint: str,
    api_key: str,
    model: str,
    audio_path: pathlib.Path,
    language: str | None = "zh",
) -> str:
    boundary = f"----DailyRadar{uuid.uuid4().hex}"
    chunks: list[bytes] = []

    def _add_field(name: str, value: str) -> None:
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        chunks.append(f"{value}\r\n".encode("utf-8"))

    _add_field("model", model)
    _add_field("response_format", "json")
    if language:
        _add_field("language", language)

    mime = "audio/mpeg" if audio_path.suffix.lower() == ".mp3" else "audio/mp4"
    chunks.append(f"--{boundary}\r\n".encode())
    chunks.append(
        f'Content-Disposition: form-data; name="file"; filename="{audio_path.name}"\r\n'.encode()
    )
    chunks.append(f"Content-Type: {mime}\r\n\r\n".encode())
    chunks.append(audio_path.read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode())

    body = b"".join(chunks)
    req = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data.get("text") or "").strip()


def _run_route_a_asr(url: str) -> tuple[str, str]:
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    sf_key = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    if not groq_key and not sf_key:
        return "", "no_asr_key"
    if not shutil.which("yt-dlp"):
        return "", "no_ytdlp"

    with tempfile.TemporaryDirectory(prefix="radar_asr_") as tmp:
        audio_path, dl_err = _download_audio(url, pathlib.Path(tmp))
        if not audio_path:
            return "", dl_err
        if groq_key:
            try:
                text = _post_asr_multipart(
                    config.GROQ_ASR_URL, groq_key, config.GROQ_ASR_MODEL, audio_path, language="zh"
                )
                if len(text) >= 40:
                    return _compress_transcript(text), "asr"
            except Exception:
                pass
        if sf_key:
            try:
                text = _post_asr_multipart(
                    config.SILICONFLOW_ASR_URL, sf_key, config.SILICONFLOW_ASR_MODEL, audio_path, language=None
                )
                if len(text) >= 40:
                    return _compress_transcript(text), "asr"
            except Exception:
                pass
    return "", "asr_failed"


def _get_wbi_mixin_key(headers: dict[str, str]) -> str:
    global _wbi_cache
    with _wbi_lock:
        if _wbi_cache:
            return _wbi_cache
    req = urllib.request.Request("https://api.bilibili.com/x/web-interface/nav", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    wbi = (data.get("data") or {}).get("wbi_img") or {}
    img_url = wbi.get("img_url", "")
    sub_url = wbi.get("sub_url", "")
    img_key = img_url.rsplit("/", 1)[-1].split(".")[0] if img_url else ""
    sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0] if sub_url else ""
    raw = img_key + sub_key
    if len(raw) < 64:
        return ""
    key = "".join(raw[i] for i in _WBI_MIXIN_TAB)[:32]
    with _wbi_lock:
        _wbi_cache = key
    return key


def _wbi_sign(params: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    mixin_key = _get_wbi_mixin_key(headers)
    if not mixin_key:
        return params
    signed = {k: v for k, v in params.items()}
    signed["wts"] = int(time.time())
    signed = dict(sorted(signed.items()))
    filtered = {
        k: "".join(ch for ch in str(v) if ch not in "!'()*")
        for k, v in signed.items()
    }
    query = urllib.parse.urlencode(filtered)
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return signed


def _run_route_b_bili_sub(bvid: str, cid: int) -> tuple[str, str]:
    sessdata = os.environ.get("BILI_SESSDATA", "").strip()
    if not sessdata:
        return "", "no_sessdata"
    if not bvid or not cid:
        return "", "missing_id"

    headers = {
        "User-Agent": config.USER_AGENT,
        "Referer": f"https://www.bilibili.com/video/{bvid}",
        "Cookie": f"SESSDATA={sessdata}; buvid3=infoc",
    }
    subtitles: list[dict[str, Any]] = []
    # Try WBI-signed v2 first, then plain v2
    for endpoint, use_wbi in (
        ("https://api.bilibili.com/x/player/wbi/v2", True),
        ("https://api.bilibili.com/x/player/v2", False),
    ):
        try:
            params: dict[str, Any] = {"bvid": bvid, "cid": cid}
            if use_wbi:
                params = _wbi_sign(params, headers)
            url = f"{endpoint}?{urllib.parse.urlencode(params)}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            subs = ((data.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
            if subs:
                subtitles = subs
                break
        except Exception:
            continue

    if not subtitles:
        return "", "no_bili_sub"

    # Prefer Chinese subtitles (ai-zh / zh-CN / zh)
    def _sub_rank(s: dict[str, Any]) -> int:
        lan = str(s.get("lan") or "").lower()
        if lan in ("zh-cn", "zh-hans"):
            return 0
        if "zh" in lan:
            return 1
        return 2

    chosen = sorted(subtitles, key=_sub_rank)[0]
    sub_url = str(chosen.get("subtitle_url") or "").strip()
    if not sub_url:
        return "", "empty_sub_url"
    if sub_url.startswith("//"):
        sub_url = "https:" + sub_url

    try:
        req = urllib.request.Request(sub_url, headers={"User-Agent": config.USER_AGENT})
        with urllib.request.urlopen(req, timeout=15) as resp:
            sub_json = json.loads(resp.read().decode("utf-8"))
        lines = [str(item.get("content") or "").strip() for item in (sub_json.get("body") or [])]
        joined = " ".join(x for x in lines if x)
        if len(joined) >= 40:
            return _compress_transcript(joined), "bili_sub"
    except Exception:
        return "", "sub_dl_failed"
    return "", "sub_empty"


def _transcribe_one(b: dict[str, Any]) -> str:
    name = b.get("name", "")
    plat = b.get("platform", "")
    url = b.get("url", "")
    dur_sec = int(b.get("duration_sec") or 0)

    if plat == "YouTube":
        text = _fetch_youtube_subs(url)
        if text:
            b["transcript"] = text
            b["transcript_source"] = "yt_sub"
            return f"OK transcript:{name}[yt_sub]={len(text)} chars"
        text, reason = _run_route_a_asr(url)
        if text:
            b["transcript"] = text
            b["transcript_source"] = "asr"
            return f"OK transcript:{name}[yt->asr]={len(text)} chars"
        return f"FALLBACK transcript:{name}[meta] (yt_sub=empty, A={reason})"

    # Bilibili: Route A (ASR) -> automatic switch to Route B (official sub) -> meta
    reason_a = "skipped_too_long"
    if dur_sec == 0 or dur_sec <= config.MAX_TRANSCRIBE_DURATION_SEC:
        text_a, reason_a = _run_route_a_asr(url)
        if text_a:
            b["transcript"] = text_a
            b["transcript_source"] = "asr"
            return f"OK transcript:{name}[A:asr]={len(text_a)} chars"

    text_b, reason_b = _run_route_b_bili_sub(str(b.get("bvid") or ""), int(b.get("cid") or 0))
    if text_b:
        b["transcript"] = text_b
        b["transcript_source"] = "bili_sub"
        return f"OK transcript:{name}[A({reason_a})->B:bili_sub]={len(text_b)} chars"
    return f"FALLBACK transcript:{name}[meta] (A={reason_a}, B={reason_b})"


def enrich_transcripts(bloggers: list[dict[str, Any]]) -> list[str]:
    """Enrich ALL recent 72h blogger videos (no per-blogger dedup) via cascade."""
    for b in bloggers:
        b.setdefault("transcript", "")
        b.setdefault("transcript_source", "meta")

    targets = [
        b
        for b in bloggers
        if b.get("is_recent_72h") and b.get("platform") != "研报图文同步"
    ][: config.MAX_TRANSCRIBE_VIDEOS]

    if not targets:
        return []

    logs: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_transcribe_one, targets))
    logs.extend(results)
    return logs
