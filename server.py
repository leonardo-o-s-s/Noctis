#!/usr/bin/env python3
"""
Noctis Downloader - Servidor local para download de vídeos de redes sociais
sem necessidade de login, utilizando yt-dlp e FFmpeg localmente.
"""

import argparse
import hashlib
import hmac
import json
import mimetypes
import os
import platform as sys_platform
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from http import HTTPStatus, cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
BIN_DIR = BASE_DIR / "bin"
CONFIG_FILE = DATA_DIR / "config.json"
LOCAL_YTDLP = BIN_DIR / "yt-dlp"


def get_ytdlp_release_url() -> str:
    """Returns the official standalone ELF binary URL (bundles its own Python)."""
    arch = sys_platform.machine().lower()
    if arch in ("x86_64", "amd64"):
        return "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux"
    if arch in ("aarch64", "arm64"):
        return "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux_aarch64"
    if arch.startswith("armv7"):
        return "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux_armv7l"
    return "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"


def is_standalone_elf(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except Exception:
        return False

DATA_DIR.mkdir(parents=True, exist_ok=True)
BIN_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_DOWNLOAD_DIR = str(Path.home() / "Downloads")
if not os.path.isdir(DEFAULT_DOWNLOAD_DIR):
    DEFAULT_DOWNLOAD_DIR = str(Path.home())

QUALITY_PRESETS = {
    "360": {"label": "360p", "height": 360},
    "480": {"label": "480p", "height": 480},
    "720": {"label": "720p HD", "height": 720},
    "1080": {"label": "1080p Full HD", "height": 1080},
    "1440": {"label": "1440p 2K", "height": 1440},
    "2160": {"label": "4K (2160p)", "height": 2160},
    "best": {"label": "Melhor disponível", "height": None},
    "audio": {"label": "Apenas áudio (MP3)", "height": None},
}


def load_config() -> dict:
    default_cfg = {
        "output_dir": DEFAULT_DOWNLOAD_DIR,
        "quality": "1080",
        "theme": "slate",
        "history": [],
    }
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                default_cfg.update(saved)
        except Exception:
            pass
    if not os.path.isdir(default_cfg.get("output_dir", "")):
        default_cfg["output_dir"] = DEFAULT_DOWNLOAD_DIR
    return default_cfg


def save_config(cfg: dict) -> None:
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


CONFIG_LOCK = threading.Lock()
CONFIG = load_config()

JOBS_LOCK = threading.Lock()
JOBS: dict[str, dict] = {}
JOB_PROCESSES: dict[str, subprocess.Popen] = {}


def get_ytdlp_executable() -> tuple[str | None, str]:
    """Returns (path_to_ytdlp, source_label)."""
    if LOCAL_YTDLP.exists() and os.access(LOCAL_YTDLP, os.X_OK):
        return str(LOCAL_YTDLP), "local"
    sys_bin = shutil.which("yt-dlp")
    if sys_bin:
        return sys_bin, "system"
    return None, "missing"


def get_ytdlp_version() -> dict:
    exe, source = get_ytdlp_executable()
    if not exe:
        return {"available": False, "version": None, "source": "missing", "outdated": True}
    try:
        res = subprocess.run(
            [exe, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        ver = res.stdout.strip()
        if res.returncode != 0 or not ver:
            return {
                "available": False,
                "version": None,
                "source": source,
                "outdated": True,
                "error": (res.stderr or "").strip()[:200],
            }
        year = 0
        m = re.match(r"^(\d{4})\.", ver)
        if m:
            year = int(m.group(1))
        outdated = year > 0 and year < 2025
        return {
            "available": True,
            "version": ver,
            "source": source,
            "outdated": outdated,
        }
    except Exception as exc:
        return {
            "available": False,
            "version": None,
            "source": source,
            "outdated": True,
            "error": str(exc),
        }


def detect_platform(url: str) -> str:
    lower = url.lower()
    if "instagram.com" in lower or "instagr.am" in lower:
        return "Instagram"
    if "tiktok.com" in lower or "vm.tiktok" in lower or "vt.tiktok" in lower:
        return "TikTok"
    if "facebook.com" in lower or "fb.watch" in lower or "fb.com" in lower:
        return "Facebook"
    if "youtube.com" in lower or "youtu.be" in lower:
        return "YouTube"
    if "x.com" in lower or "twitter.com" in lower:
        return "X / Twitter"
    if "reddit.com" in lower or "redd.it" in lower:
        return "Reddit"
    if "vimeo.com" in lower:
        return "Vimeo"
    return "Web"


def is_valid_http_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def format_duration(seconds) -> str:
    if seconds is None:
        return ""
    try:
        total = int(float(seconds))
    except (ValueError, TypeError):
        return ""
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def format_bytes(size) -> str:
    if not size:
        return ""
    try:
        val = float(size)
    except (ValueError, TypeError):
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TB"


def friendly_error_message(raw_stderr: str, platform: str = "") -> str:
    text = (raw_stderr or "").strip()
    lower = text.lower()
    if "login required" in lower or "logged-in" in lower or "cookies" in lower or "sign in" in lower:
        return (
            f"Este vídeo ({platform or 'rede social'}) parece exigir login ou ser privado. "
            "Apenas vídeos públicos podem ser baixados sem conta."
        )
    if "private" in lower or "unavailable" in lower or "not available" in lower:
        return "Este vídeo está privado, foi removido ou não está disponível publicamente."
    if "unsupported url" in lower:
        return "Link não suportado ou inválido. Verifique se copiou o endereço completo do vídeo."
    if "unable to extract" in lower or "extractor" in lower:
        return (
            "Não foi possível extrair os dados deste vídeo. "
            "Tente clicar em 'Atualizar motor' no topo para obter a versão mais recente do yt-dlp."
        )
    if "temporary failure in name resolution" in lower or "getaddrinfo" in lower or "timed out" in lower:
        return "Falha de conexão com a internet. Verifique sua rede e tente novamente."
    if "ffmpeg" in lower:
        return "O FFmpeg é necessário para unir vídeo e áudio nesta qualidade."
    if text:
        # Return last meaningful error line
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for ln in reversed(lines):
            if "error:" in ln.lower():
                return ln.split("ERROR:", 1)[-1].strip()
        return lines[-1][:260]
    return "Ocorreu um erro ao processar o vídeo."


def pick_directory_native(initial_dir: str) -> tuple[str | None, str | None]:
    """Opens a native Linux folder chooser dialog (zenity -> kdialog -> tkinter)."""
    start = initial_dir if os.path.isdir(initial_dir) else DEFAULT_DOWNLOAD_DIR
    if not start.endswith(os.sep):
        start_with_sep = start + os.sep
    else:
        start_with_sep = start

    # 1. Try zenity (GTK native)
    if shutil.which("zenity"):
        try:
            proc = subprocess.run(
                [
                    "zenity",
                    "--file-selection",
                    "--directory",
                    "--title=Escolher pasta de destino",
                    f"--filename={start_with_sep}",
                ],
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), None
            if proc.returncode == 1:
                return None, "cancelled"
        except Exception:
            pass

    # 2. Try kdialog (KDE native)
    if shutil.which("kdialog"):
        try:
            proc = subprocess.run(
                [
                    "kdialog",
                    "--getexistingdirectory",
                    start,
                    "--title",
                    "Escolher pasta de destino",
                ],
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), None
            if proc.returncode == 1:
                return None, "cancelled"
        except Exception:
            pass

    # 3. Fallback to tkinter in a separate Python subprocess (avoids main-thread restriction)
    try:
        script = (
            "import tkinter as tk; from tkinter import filedialog; "
            "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
            f"p = filedialog.askdirectory(initialdir={start!r}, title='Escolher pasta de destino'); "
            "print(p or ''); r.destroy()"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=300,
        )
        selected = proc.stdout.strip()
        if selected:
            return selected, None
        return None, "cancelled"
    except Exception as exc:
        return None, f"Não foi possível abrir o seletor de pastas: {exc}"


def inspect_video(url: str) -> dict:
    exe, _ = get_ytdlp_executable()
    if not exe:
        raise RuntimeError("yt-dlp não encontrado no sistema.")

    platform = detect_platform(url)
    cmd = [
        exe,
        "--dump-single-json",
        "--no-playlist",
        "--no-warnings",
        "--skip-download",
        url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(friendly_error_message(proc.stderr, platform))

    try:
        info = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("Resposta inválida ao analisar o vídeo.")

    # Handle playlist/carousel wrapper if yt-dlp returns entries
    if info.get("_type") == "playlist" and info.get("entries"):
        first = next((e for e in info["entries"] if e), None)
        if first:
            info = first

    formats = info.get("formats") or []
    best_audio_size = 0
    for f in formats:
        if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none"):
            sz = f.get("filesize") or f.get("filesize_approx") or 0
            if sz > best_audio_size:
                best_audio_size = sz

    # Collect available standard resolution buckets
    buckets = [360, 480, 720, 1080, 1440, 2160]
    found_heights: dict[int, int] = {}
    max_height = 0

    for f in formats:
        h = f.get("height")
        vcodec = f.get("vcodec")
        if not h or vcodec == "none":
            continue
        try:
            h = int(h)
        except (ValueError, TypeError):
            continue
        if h > max_height:
            max_height = h
        sz = f.get("filesize") or f.get("filesize_approx") or 0
        has_audio = f.get("acodec") not in (None, "none")
        est_sz = sz if has_audio or sz == 0 else (sz + best_audio_size)

        # Map height to closest standard bucket
        matched_bucket = None
        for b in buckets:
            if abs(h - b) <= max(60, int(b * 0.12)):
                matched_bucket = b
                break
        if matched_bucket is None:
            # Find nearest bucket <= h, or 360 if very small
            smaller = [b for b in buckets if b <= h]
            matched_bucket = smaller[-1] if smaller else 360

        prev = found_heights.get(matched_bucket, 0)
        if est_sz > prev or matched_bucket not in found_heights:
            found_heights[matched_bucket] = max(prev, est_sz)

    available_qualities = []
    for b in buckets:
        if b in found_heights:
            available_qualities.append(
                {
                    "key": str(b),
                    "label": QUALITY_PRESETS[str(b)]["label"],
                    "size": format_bytes(found_heights[b]),
                }
            )

    thumbnail = info.get("thumbnail") or ""
    if not thumbnail and info.get("thumbnails"):
        thumbnail = info["thumbnails"][-1].get("url", "")

    return {
        "title": info.get("title") or info.get("fulltitle") or "Vídeo sem título",
        "uploader": info.get("uploader") or info.get("channel") or info.get("creator") or "",
        "duration": format_duration(info.get("duration")),
        "thumbnail": thumbnail,
        "platform": platform,
        "max_height": max_height,
        "available_qualities": available_qualities,
        "webpage_url": info.get("webpage_url") or url,
    }


def build_ytdlp_download_cmd(exe: str, url: str, quality: str, output_dir: str) -> list[str]:
    has_ffmpeg = bool(shutil.which("ffmpeg"))
    out_template = os.path.join(output_dir, "%(title).110B [%(id)s].%(ext)s")

    cmd = [
        exe,
        "--no-playlist",
        "--newline",
        "--no-warnings",
        "--progress-template",
        "download:NOCTIS_PROG|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s|%(progress._downloaded_bytes_str)s|%(progress._total_bytes_str)s",
        "--print",
        "after_move:NOCTIS_FILE|%(filepath)s",
        "-o",
        out_template,
    ]

    if quality == "audio":
        if has_ffmpeg:
            cmd += ["-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "0"]
        else:
            cmd += ["-f", "bestaudio/best"]
    elif quality == "best":
        if has_ffmpeg:
            cmd += [
                "-f",
                "bestvideo[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/bestvideo+bestaudio/best",
                "--merge-output-format",
                "mp4",
                "--remux-video",
                "mp4",
            ]
        else:
            cmd += ["-f", "best[ext=mp4]/best"]
    else:
        try:
            height = int(quality)
        except ValueError:
            height = 1080
        if has_ffmpeg:
            fmt = (
                f"bestvideo[height<={height}][ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
                f"best[height<={height}][ext=mp4]/"
                f"bestvideo[height<={height}]+bestaudio/"
                f"best[height<={height}]/best"
            )
            cmd += ["-f", fmt, "--merge-output-format", "mp4", "--remux-video", "mp4"]
        else:
            fmt = f"best[height<={height}][ext=mp4]/best[height<={height}]/best"
            cmd += ["-f", fmt]

    cmd.append(url)
    return cmd


def _record_history(job: dict) -> None:
    entry = {
        "id": job["id"],
        "url": job["url"],
        "platform": job["platform"],
        "title": job.get("title") or job.get("filename") or "Vídeo",
        "quality": job["quality"],
        "quality_label": job["quality_label"],
        "output_dir": job["output_dir"],
        "filepath": job.get("filepath") or "",
        "filename": job.get("filename") or "",
        "filesize": job.get("filesize") or "",
        "status": job["status"],
        "completed_at": datetime.now().strftime("%d/%m %H:%M"),
    }
    with CONFIG_LOCK:
        history = CONFIG.get("history", [])
        history = [h for h in history if h.get("id") != entry["id"]]
        history.insert(0, entry)
        CONFIG["history"] = history[:25]
        save_config(CONFIG)


def run_download_job(job_id: str) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        url = job["url"]
        quality = job["quality"]
        output_dir = job["output_dir"]
        platform = job["platform"]
        job["status"] = "fetching"
        job["stage"] = "Conectando ao vídeo..."

    exe, _ = get_ytdlp_executable()
    if not exe:
        with JOBS_LOCK:
            job["status"] = "error"
            job["stage"] = "Erro"
            job["error"] = "yt-dlp não encontrado no sistema."
        return

    os.makedirs(output_dir, exist_ok=True)
    cmd = build_ytdlp_download_cmd(exe, url, quality, output_dir)

    stderr_lines: list[str] = []
    final_filepath = ""

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            universal_newlines=True,
        )
        with JOBS_LOCK:
            JOB_PROCESSES[job_id] = proc

        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue

            if line.startswith("NOCTIS_PROG|"):
                parts = line.split("|")
                if len(parts) >= 6:
                    pct_raw = parts[1].strip().replace("%", "")
                    speed = parts[2].strip()
                    eta = parts[3].strip()
                    downloaded = parts[4].strip()
                    total = parts[5].strip()
                    try:
                        pct = float(pct_raw)
                    except ValueError:
                        pct = 0.0
                    with JOBS_LOCK:
                        if job["status"] != "cancelled":
                            job["status"] = "downloading"
                            job["stage"] = "Baixando..."
                            job["percent"] = max(0.0, min(100.0, pct))
                            job["speed"] = "" if speed in ("NA", "Unknown B/s") else speed
                            job["eta"] = "" if eta in ("NA", "Unknown") else eta
                            job["downloaded"] = "" if downloaded == "NA" else downloaded
                            job["total"] = "" if total == "NA" else total
            elif line.startswith("NOCTIS_FILE|"):
                final_filepath = line.split("|", 1)[1].strip()
            elif "[Merger]" in line or "[ExtractAudio]" in line or "[Fixup" in line:
                with JOBS_LOCK:
                    if job["status"] != "cancelled":
                        job["status"] = "merging"
                        job["stage"] = "Processando vídeo e áudio (FFmpeg)..."
                        job["percent"] = 99.0
            elif "[download] Destination:" in line:
                dest = line.split("Destination:", 1)[1].strip()
                with JOBS_LOCK:
                    if not job.get("filename"):
                        job["filename"] = os.path.basename(dest)
            elif "[download]" in line and "%" in line:
                # Fallback parser for older yt-dlp without --progress-template support
                m_pct = re.search(r"(\d+(?:\.\d+)?)%", line)
                m_spd = re.search(r"at\s+(\S+/s)", line)
                m_eta = re.search(r"ETA\s+(\S+)", line)
                if m_pct:
                    with JOBS_LOCK:
                        if job["status"] != "cancelled":
                            job["status"] = "downloading"
                            job["stage"] = "Baixando..."
                            job["percent"] = float(m_pct.group(1))
                            if m_spd:
                                job["speed"] = m_spd.group(1)
                            if m_eta:
                                job["eta"] = m_eta.group(1)
            elif "ERROR:" in line or "error:" in line.lower():
                stderr_lines.append(line)
            else:
                # Keep last few diagnostic lines just in case
                if len(stderr_lines) < 30:
                    stderr_lines.append(line)

        retcode = proc.wait()

        with JOBS_LOCK:
            JOB_PROCESSES.pop(job_id, None)
            if job["status"] == "cancelled":
                job["stage"] = "Cancelado"
                return

            if retcode == 0:
                job["status"] = "completed"
                job["stage"] = "Concluído"
                job["percent"] = 100.0
                job["eta"] = ""
                if final_filepath:
                    job["filepath"] = final_filepath
                    job["filename"] = os.path.basename(final_filepath)
                    if not job.get("title") or job["title"] == "Preparando vídeo...":
                        job["title"] = os.path.splitext(job["filename"])[0]
                    if os.path.isfile(final_filepath):
                        job["filesize"] = format_bytes(os.path.getsize(final_filepath))
                _record_history(job)
            else:
                job["status"] = "error"
                job["stage"] = "Falha no download"
                job["error"] = friendly_error_message("\n".join(stderr_lines), platform)

    except Exception as exc:
        with JOBS_LOCK:
            JOB_PROCESSES.pop(job_id, None)
            if job["status"] != "cancelled":
                job["status"] = "error"
                job["stage"] = "Erro inesperado"
                job["error"] = str(exc)


def update_ytdlp_binary() -> dict:
    """Downloads or updates the local standalone yt-dlp ELF binary (no system Python dependency)."""
    if LOCAL_YTDLP.exists() and os.access(LOCAL_YTDLP, os.X_OK) and is_standalone_elf(LOCAL_YTDLP):
        try:
            proc = subprocess.run(
                [str(LOCAL_YTDLP), "-U"],
                capture_output=True,
                text=True,
                timeout=90,
            )
            info = get_ytdlp_version()
            if proc.returncode == 0 and info.get("available"):
                return {
                    "ok": True,
                    "message": f"Motor yt-dlp verificado/atualizado ({info.get('version')}).",
                    "ytdlp": info,
                }
        except Exception:
            pass

    # Download fresh standalone ELF binary (bundles its own Python runtime)
    tmp_path = BIN_DIR / "yt-dlp.tmp"
    release_url = get_ytdlp_release_url()
    try:
        req = urllib.request.Request(
            release_url,
            headers={"User-Agent": "NoctisDownloader/1.0"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp_path, "wb") as out:
            shutil.copyfileobj(resp, out)
        os.chmod(
            tmp_path,
            stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH,
        )
        tmp_path.replace(LOCAL_YTDLP)
        info = get_ytdlp_version()
        if not info.get("available"):
            raise RuntimeError(info.get("error") or "Arquivo baixado não executou corretamente.")
        return {
            "ok": True,
            "message": f"yt-dlp atualizado para a versão {info.get('version')} (binário independente).",
            "ytdlp": info,
        }
    except Exception as exc:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass
        return {
            "ok": False,
            "error": f"Não foi possível baixar o yt-dlp mais recente: {exc}",
            "ytdlp": get_ytdlp_version(),
        }


AUTH_PASSWORD = ""
BIND_HOST = "127.0.0.1"
AUTH_COOKIE_NAME = "noctis_auth"
AUTH_TTL_SECONDS = 7 * 24 * 3600
AUTH_SECRET_FILE = DATA_DIR / ".auth_secret"


def get_auth_secret() -> bytes:
    """Returns a persistent random HMAC secret for signing session cookies."""
    try:
        if AUTH_SECRET_FILE.exists():
            raw = AUTH_SECRET_FILE.read_bytes().strip()
            if len(raw) >= 32:
                return raw
        secret = secrets.token_hex(32).encode("ascii")
        AUTH_SECRET_FILE.write_bytes(secret)
        os.chmod(AUTH_SECRET_FILE, 0o600)
        return secret
    except Exception:
        return secrets.token_bytes(32)


AUTH_SECRET = get_auth_secret()


def _password_tag() -> str:
    return hashlib.sha256(AUTH_PASSWORD.encode("utf-8")).hexdigest()[:12]


def make_auth_token() -> str:
    exp = int(time.time()) + AUTH_TTL_SECONDS
    payload = f"{exp}.{_password_tag()}"
    sig = hmac.new(AUTH_SECRET, payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_auth_token(token: str) -> bool:
    if not AUTH_PASSWORD:
        return True
    if not token:
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    exp_str, ptag, sig = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    if not hmac.compare_digest(ptag, _password_tag()):
        return False
    payload = f"{exp_str}.{ptag}"
    expected_sig = hmac.new(AUTH_SECRET, payload.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected_sig)


def list_subdirectories(target_path: str, show_hidden: bool = False) -> dict:
    """Lists subdirectories for the in-browser directory picker."""
    raw = os.path.expanduser(str(target_path or "").strip())
    if not raw or not os.path.isdir(raw):
        raw = DEFAULT_DOWNLOAD_DIR if os.path.isdir(DEFAULT_DOWNLOAD_DIR) else str(Path.home())
    current = os.path.realpath(raw)
    parent = os.path.dirname(current)
    dirs = []
    try:
        with os.scandir(current) as it:
            for entry in it:
                try:
                    if not entry.is_dir():
                        continue
                    if not show_hidden and entry.name.startswith("."):
                        continue
                    dirs.append({"name": entry.name, "path": entry.path})
                except OSError:
                    continue
    except PermissionError:
        return {"ok": False, "error": "Sem permissão para listar esta pasta."}
    dirs.sort(key=lambda d: d["name"].lower())
    return {
        "ok": True,
        "current": current,
        "parent": parent if parent != current else "",
        "home": str(Path.home()),
        "downloads": DEFAULT_DOWNLOAD_DIR,
        "dirs": dirs,
    }


def find_job_filepath(job_id: str) -> tuple[str, str]:
    """Returns (filepath, filename) for a job in memory or saved history."""
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if job:
            fp = job.get("filepath") or ""
            fn = job.get("filename") or (os.path.basename(fp) if fp else "")
            return fp, fn
    with CONFIG_LOCK:
        for item in CONFIG.get("history", []):
            if item.get("id") == job_id:
                fp = item.get("filepath") or ""
                fn = item.get("filename") or (os.path.basename(fp) if fp else "")
                return fp, fn
    return "", ""


def get_lan_ip() -> str:
    """Detects the primary LAN IPv4 address for display."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return ""


class NoctisHandler(BaseHTTPRequestHandler):
    server_version = "NoctisDownloader/1.0"

    def log_message(self, format, *args):
        # Keep console output clean
        pass

    def _send_json(self, data: dict, status: int = HTTPStatus.OK, extra_headers: list | None = None) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _is_authenticated(self) -> bool:
        if not AUTH_PASSWORD:
            return True
        raw_cookie = self.headers.get("Cookie", "")
        if not raw_cookie:
            return False
        jar = cookies.SimpleCookie()
        try:
            jar.load(raw_cookie)
        except Exception:
            return False
        morsel = jar.get(AUTH_COOKIE_NAME)
        if not morsel:
            return False
        return verify_auth_token(morsel.value)

    def _require_auth(self) -> bool:
        if self._is_authenticated():
            return True
        self._send_json(
            {"ok": False, "auth_required": True, "error": "Senha necessária para acessar."},
            HTTPStatus.UNAUTHORIZED,
        )
        return False

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 1024 * 1024:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "index.html"
        rel_path = rel_path.lstrip("/")
        target = (STATIC_DIR / rel_path).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Arquivo não encontrado")
            return

        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".ico": "image/x-icon",
        }
        ctype = content_types.get(target.suffix.lower(), "application/octet-stream")
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/auth/status":
            self._send_json(
                {
                    "ok": True,
                    "auth_required": bool(AUTH_PASSWORD),
                    "authenticated": self._is_authenticated(),
                }
            )
            return

        if path.startswith("/api/") and not self._require_auth():
            return

        if path == "/api/status":
            with CONFIG_LOCK:
                cfg_copy = dict(CONFIG)
            self._send_json(
                {
                    "ok": True,
                    "auth_required": bool(AUTH_PASSWORD),
                    "config": {
                        "output_dir": cfg_copy["output_dir"],
                        "quality": cfg_copy["quality"],
                        "theme": cfg_copy["theme"],
                    },
                    "history": cfg_copy.get("history", []),
                    "ytdlp": get_ytdlp_version(),
                    "ffmpeg": bool(shutil.which("ffmpeg")),
                }
            )
            return

        if path == "/api/browse-dirs":
            qs = urllib.parse.parse_qs(parsed.query)
            req_path = (qs.get("path") or [""])[0]
            if not req_path:
                with CONFIG_LOCK:
                    req_path = CONFIG.get("output_dir") or DEFAULT_DOWNLOAD_DIR
            show_hidden = (qs.get("hidden") or ["0"])[0] == "1"
            res = list_subdirectories(req_path, show_hidden=show_hidden)
            status = HTTPStatus.OK if res.get("ok") else HTTPStatus.FORBIDDEN
            self._send_json(res, status)
            return

        if path == "/api/jobs":
            with JOBS_LOCK:
                jobs_list = sorted(
                    JOBS.values(),
                    key=lambda j: j["created_at"],
                    reverse=True,
                )
            with CONFIG_LOCK:
                history = list(CONFIG.get("history", []))
            self._send_json({"ok": True, "jobs": jobs_list, "history": history})
            return

        if path.startswith("/api/jobs/") and path.endswith("/file"):
            parts = path.strip("/").split("/")
            job_id = parts[2] if len(parts) == 4 else ""
            filepath, filename = find_job_filepath(job_id)
            if not filepath or not os.path.isfile(filepath):
                self._send_json(
                    {"ok": False, "error": "Arquivo não encontrado no servidor."},
                    HTTPStatus.NOT_FOUND,
                )
                return
            try:
                size = os.path.getsize(filepath)
                ctype = mimetypes.guess_type(filepath)[0] or "application/octet-stream"
                safe_name = filename or os.path.basename(filepath)
                ascii_name = safe_name.encode("ascii", "ignore").decode("ascii").replace('"', "").strip() or "video.mp4"
                encoded_name = urllib.parse.quote(safe_name)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(size))
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}',
                )
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                with open(filepath, "rb") as f:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                pass
            return

        if path == "/api/thumb":
            # Optional safe thumbnail proxy to avoid CORS/referrer issues on Instagram/TikTok
            qs = urllib.parse.parse_qs(parsed.query)
            thumb_url = (qs.get("url") or [""])[0]
            if not is_valid_http_url(thumb_url):
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            try:
                req = urllib.request.Request(
                    thumb_url,
                    headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    ctype = resp.headers.get("Content-Type", "image/jpeg")
                    if not ctype.startswith("image/"):
                        self.send_error(HTTPStatus.BAD_REQUEST)
                        return
                    img = resp.read(5 * 1024 * 1024)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(img)))
                self.send_header("Cache-Control", "max-age=600")
                self.end_headers()
                self.wfile.write(img)
            except Exception:
                self.send_error(HTTPStatus.BAD_GATEWAY)
            return

        self._serve_static(path)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._read_json()

        if path == "/api/auth/login":
            if not AUTH_PASSWORD:
                self._send_json({"ok": True})
                return
            pw = str(body.get("password") or "")
            if hmac.compare_digest(pw, AUTH_PASSWORD):
                token = make_auth_token()
                cookie_val = f"{AUTH_COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={AUTH_TTL_SECONDS}"
                self._send_json({"ok": True}, extra_headers=[("Set-Cookie", cookie_val)])
            else:
                time.sleep(0.3)
                self._send_json({"ok": False, "error": "Senha incorreta."}, HTTPStatus.UNAUTHORIZED)
            return

        if path == "/api/auth/logout":
            cookie_val = f"{AUTH_COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
            self._send_json({"ok": True}, extra_headers=[("Set-Cookie", cookie_val)])
            return

        if path.startswith("/api/") and not self._require_auth():
            return

        if path == "/api/mkdir":
            parent = os.path.expanduser(str(body.get("parent") or "").strip())
            name = str(body.get("name") or "").strip()
            if not parent or not os.path.isdir(parent):
                self._send_json({"ok": False, "error": "Pasta pai inválida."}, HTTPStatus.BAD_REQUEST)
                return
            if not name or "/" in name or "\\" in name or name in (".", "..") or "\x00" in name:
                self._send_json({"ok": False, "error": "Nome de pasta inválido."}, HTTPStatus.BAD_REQUEST)
                return
            new_path = os.path.join(os.path.realpath(parent), name)
            try:
                os.makedirs(new_path, exist_ok=True)
                self._send_json({"ok": True, "path": new_path})
            except Exception as exc:
                self._send_json({"ok": False, "error": f"Erro ao criar pasta: {exc}"}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/pick-directory":
            with CONFIG_LOCK:
                current_dir = body.get("initial_dir") or CONFIG.get("output_dir") or DEFAULT_DOWNLOAD_DIR
            chosen, err = pick_directory_native(current_dir)
            if chosen:
                with CONFIG_LOCK:
                    CONFIG["output_dir"] = chosen
                    save_config(CONFIG)
                self._send_json({"ok": True, "path": chosen})
            elif err == "cancelled":
                self._send_json({"ok": False, "cancelled": True})
            else:
                self._send_json({"ok": False, "error": err or "Erro ao escolher pasta"}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/set-config":
            with CONFIG_LOCK:
                if "output_dir" in body:
                    target_dir = os.path.expanduser(str(body["output_dir"]).strip())
                    if target_dir:
                        CONFIG["output_dir"] = target_dir
                if "quality" in body and body["quality"] in QUALITY_PRESETS:
                    CONFIG["quality"] = body["quality"]
                if "theme" in body and body["theme"] in ("slate", "amber"):
                    CONFIG["theme"] = body["theme"]
                save_config(CONFIG)
                out = {
                    "output_dir": CONFIG["output_dir"],
                    "quality": CONFIG["quality"],
                    "theme": CONFIG["theme"],
                }
            self._send_json({"ok": True, "config": out})
            return

        if path == "/api/open-directory":
            folder = os.path.expanduser(str(body.get("path") or "").strip())
            if not folder:
                with CONFIG_LOCK:
                    folder = CONFIG["output_dir"]
            if os.path.isfile(folder):
                folder = os.path.dirname(folder)
            if not os.path.isdir(folder):
                self._send_json({"ok": False, "error": "Pasta não encontrada."}, HTTPStatus.NOT_FOUND)
                return
            try:
                subprocess.Popen(
                    ["xdg-open", folder],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self._send_json({"ok": True})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/inspect":
            url = str(body.get("url") or "").strip()
            if not is_valid_http_url(url):
                self._send_json(
                    {"ok": False, "error": "Cole um link válido começando com http:// ou https://."},
                    HTTPStatus.BAD_REQUEST,
                )
                return
            try:
                info = inspect_video(url)
                self._send_json({"ok": True, "info": info})
            except subprocess.TimeoutExpired:
                self._send_json(
                    {"ok": False, "error": "Tempo esgotado ao analisar o link. Tente novamente."},
                    HTTPStatus.GATEWAY_TIMEOUT,
                )
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/download":
            url = str(body.get("url") or "").strip()
            quality = str(body.get("quality") or "1080").strip()
            output_dir = os.path.expanduser(str(body.get("output_dir") or "").strip())
            title_hint = str(body.get("title") or "").strip()

            if not is_valid_http_url(url):
                self._send_json(
                    {"ok": False, "error": "Cole um link válido de vídeo antes de baixar."},
                    HTTPStatus.BAD_REQUEST,
                )
                return

            if quality not in QUALITY_PRESETS:
                quality = "1080"

            if not output_dir:
                with CONFIG_LOCK:
                    output_dir = CONFIG["output_dir"]

            try:
                os.makedirs(output_dir, exist_ok=True)
            except Exception as exc:
                self._send_json(
                    {"ok": False, "error": f"Não foi possível acessar a pasta escolhida: {exc}"},
                    HTTPStatus.BAD_REQUEST,
                )
                return

            with CONFIG_LOCK:
                CONFIG["output_dir"] = output_dir
                CONFIG["quality"] = quality
                save_config(CONFIG)

            job_id = uuid.uuid4().hex[:10]
            job = {
                "id": job_id,
                "url": url,
                "platform": detect_platform(url),
                "title": title_hint or "Preparando vídeo...",
                "quality": quality,
                "quality_label": QUALITY_PRESETS[quality]["label"],
                "output_dir": output_dir,
                "status": "queued",
                "stage": "Na fila...",
                "percent": 0.0,
                "speed": "",
                "eta": "",
                "downloaded": "",
                "total": "",
                "filename": "",
                "filepath": "",
                "filesize": "",
                "error": "",
                "created_at": time.time(),
            }
            with JOBS_LOCK:
                JOBS[job_id] = job

            t = threading.Thread(target=run_download_job, args=(job_id,), daemon=True)
            t.start()

            self._send_json({"ok": True, "job": job})
            return

        if path.startswith("/api/jobs/") and path.endswith("/cancel"):
            job_id = path.split("/")[3]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                proc = JOB_PROCESSES.get(job_id)
                if job:
                    job["status"] = "cancelled"
                    job["stage"] = "Cancelando..."
                if proc and proc.poll() is None:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
            self._send_json({"ok": True})
            return

        if path == "/api/update-ytdlp":
            result = update_ytdlp_binary()
            status = HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_GATEWAY
            self._send_json(result, status)
            return

        if path == "/api/clear-history":
            with CONFIG_LOCK:
                CONFIG["history"] = []
                save_config(CONFIG)
            with JOBS_LOCK:
                done_ids = [
                    jid
                    for jid, j in JOBS.items()
                    if j["status"] in ("completed", "error", "cancelled")
                ]
                for jid in done_ids:
                    JOBS.pop(jid, None)
            self._send_json({"ok": True})
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/") and not self._require_auth():
            return
        if path.startswith("/api/jobs/"):
            job_id = path.split("/")[3]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if job and job["status"] in ("completed", "error", "cancelled"):
                    JOBS.pop(job_id, None)
            with CONFIG_LOCK:
                CONFIG["history"] = [h for h in CONFIG.get("history", []) if h.get("id") != job_id]
                save_config(CONFIG)
            self._send_json({"ok": True})
            return
        self.send_error(HTTPStatus.NOT_FOUND)


def find_free_port(preferred: int = 8765, host: str = "127.0.0.1") -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def main():
    global AUTH_PASSWORD, BIND_HOST

    parser = argparse.ArgumentParser(description="Noctis Downloader Server")
    parser.add_argument("--open", action="store_true", help="Abre no navegador ao iniciar")
    parser.add_argument("--public", action="store_true", help="Escuta na rede (0.0.0.0)")
    parser.add_argument("--host", default="", help="Endereço de bind (padrão: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Porta HTTP (padrão: 8765)")
    parser.add_argument("--password", default="", help="Senha de acesso à interface")
    args, _ = parser.parse_known_args()

    host_env = os.environ.get("NOCTIS_HOST", "").strip()
    if args.host:
        BIND_HOST = args.host
    elif args.public:
        BIND_HOST = "0.0.0.0"
    elif host_env:
        BIND_HOST = host_env
    else:
        BIND_HOST = "127.0.0.1"

    pw_env = os.environ.get("NOCTIS_PASSWORD", "")
    AUTH_PASSWORD = args.password if args.password else pw_env

    port_env = os.environ.get("NOCTIS_PORT", "").strip()
    if args.port > 0:
        port = args.port
    elif port_env.isdigit():
        port = int(port_env)
    else:
        port = find_free_port(8765, host=BIND_HOST)

    server = ThreadingHTTPServer((BIND_HOST, port), NoctisHandler)

    local_url = f"http://127.0.0.1:{port}"
    print(f"Noctis Downloader rodando em {local_url}", flush=True)
    if BIND_HOST == "0.0.0.0":
        lan_ip = get_lan_ip()
        if lan_ip:
            print(f"Acesso na rede local (Wi-Fi): http://{lan_ip}:{port}", flush=True)
    if AUTH_PASSWORD:
        print("Proteção por senha: ATIVA", flush=True)

    def handle_signal(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    if args.open:
        def _open_browser():
            time.sleep(0.4)
            try:
                subprocess.Popen(
                    ["xdg-open", local_url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass
        threading.Thread(target=_open_browser, daemon=True).start()

    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
