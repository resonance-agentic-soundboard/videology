# Resonance Videology Media Service

Videology (`resonance_videology`, port `8445`) extracts and caches short MP3 audio clips and MP4 video clips from public URLs using `yt-dlp` and `ffmpeg`.

## Core Capabilities

- **Safe Media Probing & Clipping**: Validates HTTP(S) URLs against private/loopback SSRF targets, probes stream metadata/duration (`POST /api/probe`), and extracts full or start/end-clipped MP3/MP4 outputs (`POST /api/extract` and compatibility alias `POST /api/youtube/import`).
- **Disk Cache & Manifest**: Stores extracted media in `/app/data/cache` with `/app/data/videology_manifest.json` metadata tracking and on-demand file downloads.
- **Telemetry & Config**: Streams live `yt-dlp` progress and extraction logs over SSE (`GET /api/logs/stream`) and persists duration/bitrate/format limits (`GET|POST /api/config`).
