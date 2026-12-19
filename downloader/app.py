import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import threading
import time
from typing import Optional
import urllib.parse
import urllib.request
import uuid

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from mutagen.oggopus import OggOpus
from pydantic import BaseModel, Field
import yt_dlp

MUSIC_DIR = Path(os.environ.get("MUSIC_DIR", "/music"))
AUDIO_FORMAT = os.environ.get("AUDIO_FORMAT", "opus")
MAX_CONCURRENT_DOWNLOADS = max(1, int(os.environ.get("MAX_CONCURRENT_DOWNLOADS", "2")))
MAX_HISTORY = 50

NAVIDROME_URL = os.environ.get("NAVIDROME_URL", "").rstrip("/")
NAVIDROME_USER = os.environ.get("NAVIDROME_USER", "")
NAVIDROME_PASS = os.environ.get("NAVIDROME_PASS", "")

STATIC_DIR = Path(__file__).parent / "static"

NOISE_PATTERNS = [
    r"\s*[\(\[]\s*(?:official\s+)?(?:music\s+)?(?:video|audio|lyric\s+video|lyrics|visualizer|hd|4k|mv|m/v)\s*[\)\]]",
    r"\s*[\(\[]\s*(?:clipe|v[ií]deo|[aá]udio|letra)\s+oficial\s*[\)\]]",
]
NOISE_RE = re.compile("|".join(NOISE_PATTERNS), re.IGNORECASE)
TOPIC_RE = re.compile(r"\s*-\s*Topic$", re.IGNORECASE)
INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WHITESPACE_RE = re.compile(r"\s+")
URL_RE = re.compile(r"^https?://", re.IGNORECASE)


def clean_channel(channel: Optional[str]) -> str:
    if not channel:
        return "Desconhecido"
    cleaned = TOPIC_RE.sub("", channel).strip()
    return cleaned or "Desconhecido"


def clean_title(title: Optional[str]) -> str:
    if not title:
        return "Sem título"
    cleaned = NOISE_RE.sub("", title)
    cleaned = WHITESPACE_RE.sub(" ", cleaned).strip(" -–—")
    return cleaned or title.strip()


def parse_track_metadata(raw_title: Optional[str], raw_channel: Optional[str]) -> tuple[str, str]:
    channel = clean_channel(raw_channel)
    title = clean_title(raw_title)

    # Split "Artist - Track" when YouTube titles include the artist name
    for sep in (" - ", " – ", " — ", " · "):
        if sep in title:
            left, right = title.split(sep, 1)
            left, right = left.strip(), right.strip()
            if left and right:
                return left, right

    return channel, title


def sanitize_filename(name: str, fallback: str) -> str:
    cleaned = INVALID_FILENAME_RE.sub("", name)
    cleaned = WHITESPACE_RE.sub(" ", cleaned).strip(" .")
    cleaned = cleaned[:120].strip(" .")
    return cleaned or fallback


def build_output_path(music_dir: Path, artist: str, title: str, ext: str = "opus") -> Path:
    safe_artist = sanitize_filename(artist, "Desconhecido")
    safe_title = sanitize_filename(title, "Sem titulo")
    base = music_dir.resolve()
    target = (base / safe_artist / f"{safe_title}.{ext}").resolve()
    if base not in target.parents:
        raise ValueError("Caminho de destino inválido")
    return target


def format_duration(seconds: Optional[float]) -> str:
    if not seconds or seconds <= 0:
        return ""
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def trigger_navidrome_scan() -> None:
    if not (NAVIDROME_URL and NAVIDROME_USER and NAVIDROME_PASS):
        return
    try:
        salt = secrets.token_hex(6)
        token = hashlib.md5(f"{NAVIDROME_PASS}{salt}".encode("utf-8")).hexdigest()
        params = urllib.parse.urlencode(
            {
                "u": NAVIDROME_USER,
                "t": token,
                "s": salt,
                "v": "1.16.1",
                "c": "minhasMusicas-downloader",
                "f": "json",
            }
        )
        req = urllib.request.Request(f"{NAVIDROME_URL}/rest/startScan.view?{params}")
        with urllib.request.urlopen(req, timeout=5):
            pass
    except Exception:
        # Scan trigger is best-effort; Navidrome also scans on schedule
        pass


@dataclass
class DownloadJob:
    id: str
    url: str
    artist: str
    title: str
    album: str = ""
    thumbnail: str = ""
    video_id: str = ""
    status: str = "queued"
    progress: float = 0.0
    file_path: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)


class DownloadRequest(BaseModel):
    url: str = Field(..., min_length=5)
    artist: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=200)
    album: str = Field("", max_length=200)
    thumbnail: str = Field("", max_length=1000)
    video_id: str = Field("", max_length=64)


app = FastAPI(title="minhasMusicas Downloader")

jobs_lock = threading.Lock()
jobs: dict[str, DownloadJob] = {}
executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_DOWNLOADS)


def _prune_jobs() -> None:
    if len(jobs) <= MAX_HISTORY:
        return
    finished = sorted(
        (j for j in jobs.values() if j.status in ("done", "error")),
        key=lambda j: j.created_at,
    )
    for job in finished[: max(0, len(jobs) - MAX_HISTORY)]:
        jobs.pop(job.id, None)


def _search_sync(query: str, limit: int) -> list[dict]:
    is_url = bool(URL_RE.match(query))
    target = query if is_url else f"ytsearch{limit}:{query}"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": not is_url,
        "noplaylist": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(target, download=False)

    if not info:
        return []

    entries = info.get("entries") if "entries" in info else [info]
    results = []
    for entry in entries or []:
        if not entry:
            continue
        vid = entry.get("id") or ""
        raw_title = entry.get("title") or ""
        raw_channel = entry.get("channel") or entry.get("uploader") or ""
        artist, title = parse_track_metadata(raw_title, raw_channel)
        duration = entry.get("duration")

        thumb = entry.get("thumbnail") or ""
        if not thumb:
            thumbs = entry.get("thumbnails") or []
            if thumbs:
                thumb = thumbs[-1].get("url") or ""
        if not thumb and vid:
            thumb = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"

        url = entry.get("webpage_url") or entry.get("url") or (
            f"https://www.youtube.com/watch?v={vid}" if vid else ""
        )
        if url and not URL_RE.match(url) and vid:
            url = f"https://www.youtube.com/watch?v={vid}"

        if not url:
            continue

        results.append(
            {
                "id": vid,
                "url": url,
                "raw_title": raw_title,
                "channel": clean_channel(raw_channel),
                "artist": artist,
                "title": title,
                "duration": duration,
                "duration_text": format_duration(duration),
                "thumbnail": thumb,
            }
        )
    return results


def _run_download(job_id: str) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return
        job.status = "downloading"
        job.progress = 0.0

    def progress_hook(d: dict) -> None:
        status = d.get("status")
        with jobs_lock:
            current = jobs.get(job_id)
            if not current:
                return
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                if total > 0:
                    current.progress = min(95.0, round((downloaded / total) * 95.0, 1))
            elif status == "finished":
                current.status = "processing"
                current.progress = 96.0

    try:
        target_path = build_output_path(MUSIC_DIR, job.artist, job.title, AUDIO_FORMAT)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="minhasmusicas-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            ydl_opts = {
                "format": "bestaudio/best",
                "outtmpl": str(tmp_path / "track.%(ext)s"),
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "writethumbnail": True,
                "progress_hooks": [progress_hook],
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": AUDIO_FORMAT,
                        "preferredquality": "0",
                    },
                    {"key": "FFmpegMetadata", "add_metadata": True},
                    {"key": "EmbedThumbnail", "already_have_thumbnail": False},
                ],
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([job.url])

            produced = list(tmp_path.glob(f"*.{AUDIO_FORMAT}"))
            if not produced:
                raise RuntimeError("Arquivo de áudio não foi gerado pelo conversor.")

            audio_file = produced[0]
            if AUDIO_FORMAT == "opus":
                try:
                    tags = OggOpus(audio_file)
                    tags["title"] = [job.title]
                    tags["artist"] = [job.artist]
                    if job.album:
                        tags["album"] = [job.album]
                    tags.save()
                except Exception:
                    pass

            shutil.move(str(audio_file), str(target_path))
            try:
                os.chmod(target_path, 0o644)
            except OSError:
                pass

        rel_path = str(target_path.relative_to(MUSIC_DIR.resolve())).replace("\\", "/")
        with jobs_lock:
            current = jobs.get(job_id)
            if current:
                current.status = "done"
                current.progress = 100.0
                current.file_path = rel_path

        trigger_navidrome_scan()

    except Exception as exc:
        with jobs_lock:
            current = jobs.get(job_id)
            if current:
                current.status = "error"
                current.error = str(exc)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "format": AUDIO_FORMAT}


@app.get("/api/search")
async def search(
    q: str = Query(..., min_length=1, max_length=300),
    limit: int = Query(10, ge=1, le=20),
) -> dict:
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Digite o nome da música ou cole um link.")
    try:
        items = await asyncio.to_thread(_search_sync, query, limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Erro na busca: {exc}") from exc
    return {"items": items}


@app.post("/api/download")
def start_download(req: DownloadRequest) -> dict:
    if not URL_RE.match(req.url.strip()):
        raise HTTPException(status_code=400, detail="URL inválida.")

    job = DownloadJob(
        id=uuid.uuid4().hex[:12],
        url=req.url.strip(),
        artist=req.artist.strip(),
        title=req.title.strip(),
        album=req.album.strip(),
        thumbnail=req.thumbnail.strip(),
        video_id=req.video_id.strip(),
    )

    with jobs_lock:
        jobs[job.id] = job
        _prune_jobs()

    executor.submit(_run_download, job.id)
    return asdict(job)


@app.get("/api/downloads")
def list_downloads() -> dict:
    with jobs_lock:
        ordered = sorted(jobs.values(), key=lambda j: j.created_at, reverse=True)
        return {"items": [asdict(j) for j in ordered]}


@app.delete("/api/downloads/{job_id}")
def delete_download(job_id: str) -> dict:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download não encontrado.")
        if job.status in ("queued", "downloading", "processing"):
            raise HTTPException(status_code=409, detail="Download ainda em andamento.")
        jobs.pop(job_id, None)
    return {"ok": True}


@app.post("/api/downloads/clear")
def clear_downloads() -> dict:
    with jobs_lock:
        to_remove = [jid for jid, j in jobs.items() if j.status in ("done", "error")]
        for jid in to_remove:
            jobs.pop(jid, None)
    return {"removed": len(to_remove)}
