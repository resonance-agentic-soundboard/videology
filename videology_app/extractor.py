import base64
import hashlib
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from videology_app.cache import cache_store
from videology_app.config import CACHE_DIR, CONFIG
from videology_app.schemas import ExtractRequest
from videology_app.telemetry import fmt_dur, fmt_size, vlog

logger = logging.getLogger("resonance-videology.extractor")


def _resolve_ytdlp_js_runtime() -> Optional[Tuple[str, str]]:
    """
    Resolve an available JS runtime for yt-dlp (node or deno), downloading Deno
    on demand into <DATA_ROOT>/runtimes/bin when running outside Docker.
    """
    which_node = shutil.which("node")
    which_deno = shutil.which("deno")
    if which_deno:
        return "deno", which_deno
    if which_node:
        return "node", which_node

    try:
        from resonance.runtimes import ensure_deno_runtime

        raw_root = (os.getenv("RESONANCE_DATA_ROOT") or "").strip()
        data_root = Path(raw_root) if raw_root else None
        deno_path = ensure_deno_runtime(
            data_root=data_root,
            progress_cb=lambda msg: vlog.emit("RUNTIME", msg, "INFO"),
        )
        if deno_path:
            return "deno", deno_path
    except Exception as exc:
        logger.debug("On-demand Deno runtime check skipped: %s", exc)
    return None


def build_ytdlp_cmd(*args: str) -> List[str]:
    cmd = ["yt-dlp"]
    rt = _resolve_ytdlp_js_runtime()
    if rt is not None:
        rt_name, rt_path = rt
        cmd.extend(["--js-runtimes", f"{rt_name}:{rt_path}"])
    cmd.extend(args)
    return cmd

_YTDLP_PROGRESS_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")
_YTDLP_SPEED_ETA_RE = re.compile(r"at\s+(\S+)\s+ETA\s+(\S+)")


def parse_resolution(raw_res: Optional[str]) -> Tuple[Optional[int], str]:
    val = (raw_res or "720p").strip().lower()
    if val in ("best", "max", "highest", "source"):
        return None, "best"
    m = re.match(r"^(\d{3,4})p?$", val)
    if m:
        h = max(144, min(4320, int(m.group(1))))
        return h, f"{h}p"
    return 720, "720p"


def is_valid_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url.strip())
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in ("http", "https") or not host or host == "localhost":
            return False
        ip = ipaddress.ip_address(socket.gethostbyname(host))
        return not (ip.is_private or ip.is_loopback or ip.is_link_local)
    except Exception:
        return False


def extract_canonical_id(raw_url: str) -> str:
    url = raw_url.strip()
    match = re.search(r"(?:v=|\/|youtu\.be\/|embed\/|shorts\/)([0-9A-Za-z_-]{11})", url)
    if match:
        return match.group(1)
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def run_ytdlp_with_progress(cmd: List[str], timeout_sec: int, label: str) -> None:
    """Runs yt-dlp with line-buffered progress output and emits throttled YTDLP progress events."""
    run_cmd = list(cmd)
    if "--newline" not in run_cmd:
        run_cmd.insert(1, "--newline")
    if "--progress" not in run_cmd:
        run_cmd.insert(1, "--progress")

    proc = subprocess.Popen(
        run_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    timed_out = False

    def _kill_on_timeout() -> None:
        nonlocal timed_out
        timed_out = True
        try:
            proc.kill()
        except Exception:
            pass

    timer = threading.Timer(timeout_sec, _kill_on_timeout)
    timer.start()

    tail_lines: Deque[str] = deque(maxlen=25)
    last_pct = -1.0
    last_emit_ts = 0.0
    emitted_100 = False
    stream_num = 1

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            tail_lines.append(line)

            m = _YTDLP_PROGRESS_RE.search(line)
            if m:
                pct = float(m.group(1))
                now = time.monotonic()
                if pct < last_pct - 5.0:
                    stream_num += 1
                    last_pct = -1.0
                    emitted_100 = False

                should_emit = (
                    (pct >= 100.0 and not emitted_100)
                    or (last_pct < 0.0 and pct > 0.0)
                    or ((pct - last_pct) >= 20.0)
                    or ((now - last_emit_ts) >= 2.0 and pct > last_pct)
                )
                if should_emit:
                    last_pct = pct
                    last_emit_ts = now
                    if pct >= 100.0:
                        emitted_100 = True
                    extra = ""
                    sm = _YTDLP_SPEED_ETA_RE.search(line)
                    if sm and pct < 100.0:
                        extra = f" ({sm.group(1)}, ETA {sm.group(2)})"
                    stream_tag = f" [stream {stream_num}]" if stream_num > 1 else ""
                    vlog.emit("YTDLP", f"Download {pct:.0f}%{extra} — {label}{stream_tag}", "INFO")
            elif line.startswith("[Merger]"):
                vlog.emit("YTDLP", f"Merging downloaded streams — {label}", "INFO")

        proc.wait()
    finally:
        timer.cancel()

    if timed_out:
        raise RuntimeError(f"yt-dlp timed out after {timeout_sec}s ({label})")
    if proc.returncode != 0:
        err_detail = "\n".join(list(tail_lines)[-8:]).strip()
        raise RuntimeError(err_detail or f"yt-dlp failed with exit code {proc.returncode}")


def probe_media_sync(url: str, emit_log: bool = True) -> Dict[str, Any]:
    if not is_valid_url(url):
        raise ValueError("Invalid or restricted URL")

    canonical_id = extract_canonical_id(url)
    if emit_log:
        vlog.emit("PROBE", f"Probing metadata for {url.strip()}", "INFO")

    t0 = time.perf_counter()
    cmd = build_ytdlp_cmd(
        "--no-playlist",
        "--dump-single-json",
        "--no-warnings",
        url.strip(),
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Failed to probe media URL via yt-dlp")

    meta = json.loads(proc.stdout)

    heights = set()
    for f in meta.get("formats") or []:
        vcodec = f.get("vcodec")
        height = f.get("height")
        if vcodec and vcodec != "none" and isinstance(height, (int, float)) and height >= 144:
            heights.add(int(height))

    result = {
        "canonicalId": canonical_id,
        "title": meta.get("title") or "Unknown Media",
        "uploader": meta.get("uploader") or meta.get("channel") or "",
        "duration": float(meta.get("duration") or 0.0),
        "thumbnail": meta.get("thumbnail") or "",
        "description": (meta.get("description") or "")[:300],
        "webpageUrl": meta.get("webpage_url") or url,
        "resolutions": sorted(heights, reverse=True),
    }
    if emit_log:
        vlog.emit(
            "PROBE",
            f"Probed \"{result['title']}\" ({fmt_dur(result['duration'])}, id={canonical_id}) in {time.perf_counter() - t0:.1f}s",
            "INFO",
        )
    return result


def extract_media_sync(req: ExtractRequest) -> Dict[str, Any]:
    t0 = time.perf_counter()
    if not is_valid_url(req.url):
        raise ValueError("Invalid or restricted media URL")

    canonical_id = extract_canonical_id(req.url)
    raw_fmt = (req.format or CONFIG["default_format"]).lower().strip(".")
    is_video = raw_fmt == "mp4" or bool(req.retainVideo)
    fmt = "mp4" if is_video else raw_fmt
    if fmt not in ("mp4", "mp3", "ogg", "wav", "m4a"):
        fmt = "mp3"
    bitrate = req.bitrate or CONFIG["default_bitrate"]
    max_height, res_tag = parse_resolution(req.resolution)

    range_desc = (
        "full"
        if req.fullDuration
        else f"{float(req.startSec or 0):.1f}s-{f'{float(req.endSec):.1f}s' if req.endSec is not None else 'end'}"
    )
    mode_tag = f"{fmt.upper()} [{res_tag}]" if is_video else fmt.upper()
    vlog.emit(
        "EXTRACT",
        f"Starting {mode_tag} extraction for {canonical_id} (range={range_desc}, bitrate={bitrate})",
        "INFO",
    )

    video_title = (req.title or "").strip()
    total_duration = 0.0

    canonical_video_file = CACHE_DIR / f"canonical_{canonical_id}_{res_tag}.mp4"
    canonical_audio_file = CACHE_DIR / f"canonical_{canonical_id}.mp3"

    source_file = None
    was_cached = False

    if is_video:
        canon_manifest_key = f"canon_{canonical_id}_mp4_{res_tag}"
        if canonical_video_file.exists():
            source_file = canonical_video_file
            was_cached = True
            canon_info = cache_store.manifest.get(canon_manifest_key)
            if canon_info and not video_title:
                video_title = canon_info.get("title", "YouTube Video")
                total_duration = float(canon_info.get("duration", 0.0))
            vlog.emit("CACHE", f"Canonical cache HIT: reusing {canonical_video_file.name}", "INFO")
        else:
            logger.info("Downloading canonical MP4 (%s) for '%s' (%s)...", res_tag, canonical_id, req.url)
            vlog.emit("YTDLP", f"Downloading canonical MP4 [{res_tag}] ({canonical_id})...", "INFO")
            with tempfile.TemporaryDirectory(dir=CACHE_DIR) as tmpdir:
                tmp_path = Path(tmpdir)
                raw_template = str(tmp_path / "raw.%(ext)s")

                fmt_selector = (
                    f"bestvideo[height<={max_height}]+bestaudio/best[height<={max_height}]/best"
                    if max_height is not None
                    else "bestvideo+bestaudio/best"
                )
                dl_cmd = build_ytdlp_cmd(
                    "--no-playlist",
                    "-f", fmt_selector,
                    "--merge-output-format", "mp4",
                    "-o", raw_template,
                    req.url.strip(),
                )
                run_ytdlp_with_progress(dl_cmd, timeout_sec=180, label=f"{canonical_id} MP4 ({res_tag})")

                downloaded = list(tmp_path.glob("raw.*"))
                if not downloaded:
                    raise RuntimeError("yt-dlp completed without producing a media file")

                dl_file = downloaded[0]
                if dl_file.suffix.lower() != ".mp4":
                    vlog.emit("FFMPEG", f"Remuxing {dl_file.name} -> {canonical_video_file.name}", "INFO")
                    ff_remux = ["ffmpeg", "-y", "-i", str(dl_file), "-c", "copy", str(canonical_video_file)]
                    remux_proc = subprocess.run(ff_remux, capture_output=True, text=True, timeout=120)
                    if remux_proc.returncode != 0 or not canonical_video_file.exists():
                        raise RuntimeError(remux_proc.stderr.strip() or "FFmpeg MP4 remux failed")
                else:
                    shutil.move(str(dl_file), str(canonical_video_file))

                source_file = canonical_video_file

                try:
                    probe_meta = probe_media_sync(req.url, emit_log=False)
                    video_title = video_title or probe_meta.get("title", "YouTube Video")
                    total_duration = float(probe_meta.get("duration", 0.0))
                except Exception:
                    pass

                cache_store.record_canonical(
                    canonical_id,
                    video_title or canonical_id,
                    total_duration,
                    canonical_video_file,
                    media_type="video",
                    variant=res_tag,
                )
                vlog.emit(
                    "CACHE",
                    f"Saved canonical video {canonical_video_file.name} ({fmt_size(canonical_video_file.stat().st_size)})",
                    "INFO",
                )
    else:
        existing_videos = sorted(CACHE_DIR.glob(f"canonical_{canonical_id}*.mp4"))
        if existing_videos:
            source_file = existing_videos[0]
            was_cached = True
            canon_info = next(
                (
                    v for v in cache_store.manifest.values()
                    if v.get("type") == "canonical"
                    and v.get("canonicalId") == canonical_id
                    and v.get("format") == "mp4"
                ),
                None,
            )
            if canon_info and not video_title:
                video_title = canon_info.get("title", "YouTube Sound")
                total_duration = float(canon_info.get("duration", 0.0))
            vlog.emit("CACHE", f"Canonical cache HIT: reusing {source_file.name}", "INFO")
        elif canonical_audio_file.exists():
            source_file = canonical_audio_file
            was_cached = True
            canon_info = cache_store.manifest.get(f"canon_{canonical_id}_mp3")
            if canon_info and not video_title:
                video_title = canon_info.get("title", "YouTube Sound")
                total_duration = float(canon_info.get("duration", 0.0))
            vlog.emit("CACHE", f"Canonical cache HIT: reusing {canonical_audio_file.name}", "INFO")
        else:
            logger.info("Downloading canonical audio source for '%s' (%s)...", canonical_id, req.url)
            vlog.emit("YTDLP", f"Downloading canonical audio source ({canonical_id})...", "INFO")
            with tempfile.TemporaryDirectory(dir=CACHE_DIR) as tmpdir:
                tmp_path = Path(tmpdir)
                raw_template = str(tmp_path / "raw.%(ext)s")

                dl_cmd = build_ytdlp_cmd(
                    "--no-playlist",
                    "-f", "bestaudio/best",
                    "-o", raw_template,
                    req.url.strip(),
                )
                run_ytdlp_with_progress(dl_cmd, timeout_sec=90, label=f"{canonical_id} audio")

                downloaded = list(tmp_path.glob("raw.*"))
                if not downloaded:
                    raise RuntimeError("yt-dlp completed without producing an audio file")

                canonical_tmp = CACHE_DIR / f"canonical_{canonical_id}.tmp.mp3"
                vlog.emit("FFMPEG", f"Normalizing canonical MP3 (192k) for {canonical_id}...", "INFO")
                ff_canon = [
                    "ffmpeg", "-y", "-i", str(downloaded[0]),
                    "-vn", "-acodec", "libmp3lame", "-b:a", "192k",
                    str(canonical_tmp),
                ]
                ff_proc = subprocess.run(ff_canon, capture_output=True, text=True, timeout=60)
                if ff_proc.returncode != 0 or not canonical_tmp.exists():
                    raise RuntimeError(ff_proc.stderr.strip() or "FFmpeg canonical conversion failed")

                canonical_tmp.replace(canonical_audio_file)
                source_file = canonical_audio_file

                try:
                    probe_meta = probe_media_sync(req.url, emit_log=False)
                    video_title = video_title or probe_meta.get("title", "YouTube Sound")
                    total_duration = float(probe_meta.get("duration", 0.0))
                except Exception:
                    pass

                cache_store.record_canonical(
                    canonical_id,
                    video_title or canonical_id,
                    total_duration,
                    canonical_audio_file,
                    media_type="audio",
                )
                vlog.emit(
                    "CACHE",
                    f"Saved canonical audio {canonical_audio_file.name} ({fmt_size(canonical_audio_file.stat().st_size)})",
                    "INFO",
                )

    if not video_title:
        video_title = "YouTube Media"

    full_duration = bool(req.fullDuration)
    if full_duration:
        start = 0.0
        end = total_duration if total_duration > 0 else None
        clip_duration = total_duration
    else:
        start = max(0.0, float(req.startSec)) if req.startSec is not None else 0.0
        end = float(req.endSec) if req.endSec is not None else (total_duration if total_duration > 0 else start + 30.0)
        clip_duration = end - start

        max_limit = CONFIG["max_clip_duration_sec"]
        if clip_duration <= 0.05 or clip_duration > max_limit:
            raise ValueError(
                f"Clip duration must be between 0.1s and {max_limit}s (requested {clip_duration:.1f}s). "
                f"Adjust start/end trim, or check 'Grab Entire Media' for full duration."
            )

    sound_id = req.soundId or f"usr_{int(time.time() * 1000)}_{canonical_id[:5]}"
    out_clip = CACHE_DIR / f"{sound_id}.{fmt}"

    if fmt == "mp4":
        if full_duration and source_file.suffix.lower() == ".mp4":
            ffmpeg_cmd = ["ffmpeg", "-y", "-i", str(source_file), "-c", "copy", str(out_clip)]
        else:
            ffmpeg_cmd = [
                "ffmpeg", "-y",
                "-ss", str(start),
                "-to", str(end),
                "-i", str(source_file),
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "22",
                "-c:a", "aac",
                "-b:a", bitrate or "192k",
                "-movflags", "+faststart",
                str(out_clip),
            ]
    else:
        if full_duration:
            ffmpeg_cmd = ["ffmpeg", "-y", "-i", str(source_file), "-vn"]
        else:
            ffmpeg_cmd = ["ffmpeg", "-y", "-ss", str(start), "-to", str(end), "-i", str(source_file), "-vn"]

        if fmt == "mp3":
            ffmpeg_cmd += ["-acodec", "libmp3lame", "-b:a", bitrate]
        elif fmt == "ogg":
            ffmpeg_cmd += ["-acodec", "libvorbis", "-b:a", bitrate]
        elif fmt == "wav":
            ffmpeg_cmd += ["-acodec", "pcm_s16le", "-ar", "48000"]
        elif fmt == "m4a":
            ffmpeg_cmd += ["-acodec", "aac", "-b:a", bitrate]
        else:
            ffmpeg_cmd += ["-acodec", "libmp3lame", "-b:a", bitrate]

        ffmpeg_cmd.append(str(out_clip))

    ff_range = "full stream" if full_duration else f"{start:.1f}s -> {end:.1f}s"
    vlog.emit("FFMPEG", f"Transcoding {fmt.upper()} ({ff_range}) -> {out_clip.name}...", "INFO")
    t_ff = time.perf_counter()
    slice_proc = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, timeout=180)
    if slice_proc.returncode != 0 or not out_clip.exists():
        raise RuntimeError(slice_proc.stderr.strip() or f"FFmpeg processing failed for {fmt}")

    file_size = out_clip.stat().st_size
    vlog.emit(
        "FFMPEG",
        f"Encoded {out_clip.name} ({fmt_size(file_size)}) in {time.perf_counter() - t_ff:.1f}s",
        "INFO",
    )
    cache_store.record_clip(
        sound_id=sound_id,
        canonical_id=canonical_id,
        title=video_title,
        duration=clip_duration,
        filepath=out_clip,
        start_sec=start if not full_duration else None,
        end_sec=end if not full_duration else None,
        is_full=full_duration,
    )

    data_url = ""
    if file_size < 12 * 1024 * 1024 and fmt != "mp4":
        raw_bytes = out_clip.read_bytes()
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        mime = f"audio/{fmt}" if fmt != "wav" else "audio/wav"
        data_url = f"data:{mime};base64,{b64}"

    media_url = f"/data/cache/{out_clip.name}"
    download_url = f"/api/download/{out_clip.name}"

    vlog.emit(
        "EXTRACT",
        (
            f"Ready: \"{video_title}\" -> {out_clip.name} "
            f"({fmt_size(file_size)}, {fmt_dur(clip_duration)}, cache={'HIT' if was_cached else 'MISS'}) "
            f"in {time.perf_counter() - t0:.1f}s"
        ),
        "INFO",
    )

    return {
        "status": "imported",
        "soundId": sound_id,
        "title": video_title,
        "audioData": data_url or media_url,
        "mediaUrl": media_url,
        "downloadUrl": download_url,
        "filename": out_clip.name,
        "duration": round(clip_duration, 2) if clip_duration else 0.0,
        "sizeBytes": file_size,
        "canonicalId": canonical_id,
        "cached": was_cached,
        "format": fmt,
        "bitrate": bitrate,
        "resolution": res_tag if fmt == "mp4" else None,
        "isFull": full_duration,
        "mediaType": "video" if fmt == "mp4" else "audio",
    }
