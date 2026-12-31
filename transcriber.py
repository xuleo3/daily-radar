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
import urllib.error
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
_buvid_cache: tuple[str, str] | None = None
_buvid_lock = threading.Lock()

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


def _get_bili_buvid() -> tuple[str, str]:
    global _buvid_cache
    with _buvid_lock:
        if _buvid_cache:
            return _buvid_cache
    try:
        req = urllib.request.Request(
            "https://api.bilibili.com/x/frontend/finger/spi",
            headers={"User-Agent": config.USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        b3 = str((data.get("data") or {}).get("b_3") or "")
        b4 = str((data.get("data") or {}).get("b_4") or "")
        if b3:
            with _buvid_lock:
                _buvid_cache = (b3, b4)
            return b3, b4
    except Exception:
        pass
    return "infoc", ""


_BILI_UPOS_MIRRORS = (
    "upos-sz-mirrorcoso1.bilivideo.com",
    "upos-sz-mirrorcos.bilivideo.com",
    "upos-sz-mirrorhw.bilivideo.com",
    "upos-sz-mirrorali.bilivideo.com",
)


def _download_bili_audio_direct(bvid: str, cid: int, tmpdir: pathlib.Path) -> tuple[pathlib.Path | None, str]:
    """Fetch smallest DASH audio (or progressive durl fallback) via Bilibili playurl JSON API."""
    if not bvid or not cid:
        return None, "missing_id"
    b3, b4 = _get_bili_buvid()
    cookie_str = f"buvid3={b3}; buvid4={b4}" if b4 else f"buvid3={b3}"
    headers = {
        "User-Agent": config.USER_AGENT,
        "Referer": f"https://www.bilibili.com/video/{bvid}",
        "Cookie": cookie_str,
    }
    raw_urls: list[str] = []
    try:
        for fnval in (16, 0):
            url = f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}&qn=16&fnval={fnval}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            code = data.get("code")
            if code != 0:
                if fnval == 16:
                    continue
                return None, f"playurl_code_{code}"
            pdata = data.get("data") or {}
            audios = (pdata.get("dash") or {}).get("audio") or []
            if audios:
                smallest = sorted(audios, key=lambda a: int(a.get("bandwidth") or 999999999))[0]
                primary = smallest.get("baseUrl") or smallest.get("base_url") or ""
                if primary:
                    raw_urls.append(primary)
                for bu in (smallest.get("backupUrl") or smallest.get("backup_url") or []):
                    if bu and bu not in raw_urls:
                        raw_urls.append(bu)
                break
            durls = pdata.get("durl") or []
            if durls:
                primary = durls[0].get("url") or ""
                if primary:
                    raw_urls.append(primary)
                for bu in (durls[0].get("backup_url") or []):
                    if bu and bu not in raw_urls:
                        raw_urls.append(bu)
                break
        if not raw_urls:
            return None, "playurl_no_audio"
    except Exception as e:
        return None, f"playurl_exc:{type(e).__name__}"

    # Prefer official UPOS mirrors over PCDN (mcdn/edge.mountaintoys) which 403 on cloud IPs
    urls: list[str] = []
    base_for_mirror = raw_urls[-1]
    parsed_base = urllib.parse.urlparse(base_for_mirror)
    for mirror in _BILI_UPOS_MIRRORS:
        swapped = parsed_base._replace(netloc=mirror).geturl()
        if swapped not in urls:
            urls.append(swapped)
    for u in raw_urls:
        if u not in urls:
            urls.append(u)

    raw_path = tmpdir / "audio.m4s"
    max_bytes = 35 * 1024 * 1024
    last_err = "cdn_dl_failed"
    for aurl in urls:
        try:
            dl_req = urllib.request.Request(
                aurl,
                headers={
                    "User-Agent": config.USER_AGENT,
                    "Referer": "https://www.bilibili.com/",
                    "Origin": "https://www.bilibili.com",
                },
            )
            total = 0
            with urllib.request.urlopen(dl_req, timeout=45) as resp, raw_path.open("wb") as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        return None, "audio_too_large"
                    f.write(chunk)
            if total > 1024:
                break
        except urllib.error.HTTPError as e:
            last_err = f"cdn_err:HTTP_{e.code}"
            if raw_path.exists():
                raw_path.unlink(missing_ok=True)
        except Exception as e:
            last_err = f"cdn_err:{type(e).__name__}"
            if raw_path.exists():
                raw_path.unlink(missing_ok=True)
    else:
        return None, last_err

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        out_mp3 = tmpdir / "audio_small.mp3"
        ff_cmd = [
            ffmpeg, "-y", "-i", str(raw_path),
            "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k",
            str(out_mp3),
        ]
        try:
            subprocess.run(ff_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, check=False)
            if out_mp3.exists() and out_mp3.stat().st_size > 1024:
                if out_mp3.stat().st_size / (1024 * 1024) > 24.5:
                    return None, "mp3_too_large"
                return out_mp3, ""
        except Exception:
            pass

    size_mb = raw_path.stat().st_size / (1024 * 1024)
    if size_mb > 24.5:
        return None, "audio_too_large"
    m4a_path = tmpdir / "audio.m4a"
    raw_path.rename(m4a_path)
    return m4a_path, ""


def _run_route_a_asr(url: str, bvid: str = "", cid: int = 0) -> tuple[str, str]:
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    sf_key = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    if not groq_key and not sf_key:
        return "", "no_asr_key"

    with tempfile.TemporaryDirectory(prefix="radar_asr_") as tmp:
        tmpdir = pathlib.Path(tmp)
        audio_path: pathlib.Path | None = None
        dl_via = "ytdlp"
        dl_err = ""

        if bvid and cid and "bilibili.com" in url:
            audio_path, dl_err = _download_bili_audio_direct(bvid, cid, tmpdir)
            if audio_path:
                dl_via = "playurl"

        if not audio_path:
            if shutil.which("yt-dlp"):
                yt_path, yt_err = _download_audio(url, tmpdir)
                if yt_path:
                    audio_path = yt_path
                    dl_via = "ytdlp"
                else:
                    dl_err = f"{dl_err}|{yt_err}" if dl_err else yt_err
            elif not dl_err:
                dl_err = "no_ytdlp"

        if not audio_path:
            return "", dl_err or "audio_dl_failed"

        if groq_key:
            try:
                text = _post_asr_multipart(
                    config.GROQ_ASR_URL, groq_key, config.GROQ_ASR_MODEL, audio_path, language="zh"
                )
                if len(text) >= 40:
                    return _compress_transcript(text), f"{dl_via}->asr"
            except Exception:
                pass
        if sf_key:
            try:
                text = _post_asr_multipart(
                    config.SILICONFLOW_ASR_URL, sf_key, config.SILICONFLOW_ASR_MODEL, audio_path, language=None
                )
                if len(text) >= 40:
                    return _compress_transcript(text), f"{dl_via}->asr"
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

    # Bilibili: Route A (direct playurl -> yt-dlp -> ASR) -> Route B (official sub) -> meta
    reason_a = "skipped_too_long"
    bvid = str(b.get("bvid") or "")
    cid = int(b.get("cid") or 0)
    if dur_sec == 0 or dur_sec <= config.MAX_TRANSCRIBE_DURATION_SEC:
        text_a, reason_a = _run_route_a_asr(url, bvid=bvid, cid=cid)
        if text_a:
            b["transcript"] = text_a
            b["transcript_source"] = "asr"
            return f"OK transcript:{name}[A:{reason_a}]={len(text_a)} chars"

    text_b, reason_b = _run_route_b_bili_sub(bvid, cid)
    if text_b:
        b["transcript"] = text_b
        b["transcript_source"] = "bili_sub"
        return f"OK transcript:{name}[A({reason_a})->B:bili_sub]={len(text_b)} chars"
    return f"FALLBACK transcript:{name}[meta] (A={reason_a}, B={reason_b})"


def enrich_transcripts(bloggers: list[dict[str, Any]]) -> list[str]:
    """Enrich ALL 24h blogger videos (no per-blogger dedup) via cascade."""
    for b in bloggers:
        b.setdefault("transcript", "")
        b.setdefault("transcript_source", "meta")

    targets = [
        b
        for b in bloggers
        if b.get("platform") != "研报图文同步"
    ][: config.MAX_TRANSCRIBE_VIDEOS]

    if not targets:
        return []

    logs: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_transcribe_one, targets))
    logs.extend(results)
    return logs
