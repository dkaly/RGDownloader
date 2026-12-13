from flask import Flask, render_template, request, send_file, flash, after_this_request, jsonify
app = Flask(__name__)
import os
import yt_dlp
import uuid
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import defaultdict
import subprocess
import threading
import time
import logging

EASTERN = ZoneInfo("America/New_York")


def today_eastern():
    """Calendar day in US Eastern time (resets at midnight ET, not UTC)."""
    return datetime.now(EASTERN).date()

# Logging (kept exactly as you wanted)
logging.basicConfig(level=logging.INFO)
app.logger.setLevel(logging.INFO)

download_counts = defaultdict(int)
download_lock = threading.Lock()
FFMPEG_TIMEOUT = 180
MAX_DURATION_SECONDS = 90
MAX_FILE_BYTES = 80 * 1024 * 1024
TOO_LONG_MESSAGE = "This video is too long. Only videos up to 90 seconds can be downloaded."
TOO_LARGE_MESSAGE = "This video is too large. Only videos up to 80 MB can be downloaded."
app.secret_key = 'your-secret-key'

# Rate limiting
limiter = Limiter(get_remote_address, app=app, default_limits=["5 per minute"])

# Security: block scanners
@app.before_request
def block_known_attacks():
    blacklist = [
        '.env', 'phpinfo', 'phpinfo.php',
        'portal/.env', 'api/.env', 'app/.env', 'env/.env',
        'new/.env.local', 'new/.env.production', 'new/.env.staging',
        'wlwmanifest.xml', 'xmlrpc.php', 'wp-includes'
    ]
    path = request.path.lower()
    if any(entry in path for entry in blacklist):
        return "Access Denied", 403

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)


# Simple mobile detector
def is_mobile_request():
    ua = request.headers.get('User-Agent', '').lower()
    indicators = [
        'mobile', 'android', 'iphone', 'ipad', 'ipod',
        'blackberry', 'webos', 'windows phone'
    ]
    return any(ind in ua for ind in indicators)


@app.route('/', methods=['GET'])
def index():
    return render_template(
        'index.html',
        header_message=" Works with TikTok, Youtube, and more. ",
        downloads_today=download_counts[str(today_eastern())]
    )


# === AJAX Processing Endpoint ===
@app.route('/process', methods=['POST'])
@limiter.limit("10 per minute")
def process_download():

    # Frontend sends FormData, so request.form is correct
    url = request.form.get('url', '').strip()

    if not url:
        return jsonify({"status": "error", "message": "No URL provided"}), 400

    url_lower = url.lower()
    host = url_lower.split("/")[2] if url_lower.startswith("http") and len(url_lower.split("/")) > 2 else ""

    # Simple validation
    if "/users/" in url_lower and host.endswith("gifs.com"):
        return jsonify({"status": "error", "message": "Please paste the video link, not a profile link."}), 400

    if "hub.com" in url_lower:
        return jsonify({"status": "error", "message": "This link type is not allowed."}), 400

    if "twitter.com" in url_lower or "://x.com" in url_lower or url_lower.startswith("x.com") or "t.co/" in url_lower:
        return jsonify({
            "status": "error",
            "message": "Twitter/X videos are temporarily unavailable to download"
        }), 400

    if not download_lock.acquire(blocking=False):
        return jsonify({
            "status": "error",
            "message": "Server is busy. Try again in a moment."
        }), 429

    try:
        return _process_download(url, url_lower)
    finally:
        download_lock.release()


def _process_download(url, url_lower):
    try:
        app.logger.info("=== AJAX PROCESS STARTED ===")

        video_id = str(uuid.uuid4())
        temp_path = os.path.join(DOWNLOAD_DIR, f"{video_id}_src.mp4")
        final_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")

        start_time = time.time()

        # Step 1: Download
        # Prefer 1080p. best[height<=1080] picks the highest format at or below
        # 1080, so a 720p file is only used when the site has nothing better.
        # 4K is skipped when 1080 exists, because the compressor would scale it
        # back down after the large download. A single file is preferred so
        # video and audio are not downloaded twice. noplaylist stops a playlist
        # or profile link from pulling every video.
        ydl_opts_download = {
            'format': 'best[height<=1080][ext=mp4]/best[height<=1080]/best[ext=mp4]/best',
            'outtmpl': os.path.join(DOWNLOAD_DIR, f"{video_id}_src.%(ext)s"),
            'merge_output_format': 'mp4',
            'noplaylist': True,
            'socket_timeout': 30,
            'quiet': True,
            'no_warnings': True,
            'noprogress': True,
            'no_color': True,
        }

        # TikTok needs browser TLS impersonation. Must be an ImpersonateTarget
        # object (a plain string crashes yt-dlp with an empty AssertionError).
        if 'tiktok.com' in url_lower or 'vt.tiktok.com' in url_lower:
            try:
                from yt_dlp.networking.impersonate import ImpersonateTarget
                ydl_opts_download['impersonate'] = ImpersonateTarget(client='chrome')
            except Exception as impersonate_err:
                app.logger.warning(f"TikTok impersonation unavailable: {impersonate_err}")

        # Optional residential/datacenter proxy for sites that block Render IPs.
        proxy = os.environ.get('YTDLP_PROXY', '').strip()
        if proxy:
            ydl_opts_download['proxy'] = proxy

        with yt_dlp.YoutubeDL(ydl_opts_download) as ydl:
            info = ydl.extract_info(url, download=False)

        duration = info.get('duration') if info else None
        if duration and duration > MAX_DURATION_SECONDS:
            app.logger.info(f"Rejected long video ({duration:.0f}s): {url}")
            return jsonify({"status": "error", "message": TOO_LONG_MESSAGE}), 400

        size = _media_bytes(info)
        if size and size > MAX_FILE_BYTES:
            app.logger.info(f"Rejected large video ({size} bytes): {url}")
            return jsonify({"status": "error", "message": TOO_LARGE_MESSAGE}), 400

        ydl_opts_download['max_filesize'] = MAX_FILE_BYTES
        with yt_dlp.YoutubeDL(ydl_opts_download) as ydl:
            ydl.download([url])

        files = [path for path in _job_files(video_id) if not path.endswith('.part')]
        source = temp_path if temp_path in files else (max(files, key=os.path.getsize) if files else None)
        if not source:
            raise Exception("Download failed: temp file missing.")
        if source != temp_path:
            subprocess.run([
                'ffmpeg', '-i', source,
                '-c', 'copy',
                '-movflags', '+faststart',
                '-y', temp_path,
            ], check=True, timeout=FFMPEG_TIMEOUT)

        for path in _job_files(video_id):
            if path != temp_path:
                try:
                    os.remove(path)
                except OSError:
                    pass

        if not os.path.exists(temp_path):
            raise Exception("Download failed: temp file missing.")

        # Step 2: Compression rules
        original_size = os.path.getsize(temp_path) / (1024 * 1024)

        if is_mobile_request():
            # Mobile
            if original_size <= 12:
                os.rename(temp_path, final_path)
                final_size = original_size
            else:
                subprocess.run([
                    'ffmpeg', '-threads', '1', '-i', temp_path,
                    '-threads', '2',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '32',
                    '-c:a', 'copy',
                    '-y', final_path
                ], check=True, timeout=FFMPEG_TIMEOUT)
                final_size = os.path.getsize(final_path) / (1024 * 1024)
                os.remove(temp_path)
        else:
            # Desktop
            if original_size > 10:
                ffmpeg_args = [
                    'ffmpeg', '-threads', '1', '-i', temp_path,
                    '-threads', '2',
                    '-vf', "scale='min(1920,iw)':-2,fps=30",
                    '-c:v', 'libx264',
                    '-preset', 'superfast',
                    '-crf', '25',
                    '-maxrate', '8000k',
                    '-bufsize', '16000k',
                    '-c:a', 'aac',
                    '-b:a', '128k',
                    '-movflags', '+faststart',
                    '-y',
                    final_path
                ]
                subprocess.run(ffmpeg_args, check=True, timeout=FFMPEG_TIMEOUT)
                final_size = os.path.getsize(final_path) / (1024 * 1024)
                os.remove(temp_path)
            else:
                os.rename(temp_path, final_path)
                final_size = original_size

        # Logs
        end_time = time.time()
        app.logger.info(f"⏱️ Time: {end_time - start_time:.1f}s")
        app.logger.info(f"📁 Size: {original_size:.1f}MB → {final_size:.1f}MB")
        app.logger.info(f"📱 Mobile: {is_mobile_request()}")
        app.logger.info(f"🔗 URL: {url}")
        app.logger.info("─" * 50)

        # Count successful downloads
        download_counts[str(today_eastern())] += 1

        return jsonify({"status": "ready", "file_id": video_id}), 200

    except Exception as e:
        app.logger.error("❌ PROCESS FAILED")
        app.logger.error("%s: %s", type(e).__name__, e or repr(e))
        _cleanup_download(locals().get("video_id"))
        message = "Processing failed. Try again later."
        error_text = str(e).lower()
        if "max-filesize" in error_text or "larger than max" in error_text:
            message = TOO_LARGE_MESSAGE
        status_code = 400 if message == TOO_LARGE_MESSAGE else 500
        return jsonify({"status": "error", "message": message}), status_code



def _media_bytes(info):
    if not info:
        return None
    size = info.get('filesize') or info.get('filesize_approx')
    if size:
        return size
    total = 0
    found = False
    for fmt in info.get('requested_formats') or []:
        part = fmt.get('filesize') or fmt.get('filesize_approx')
        if part:
            found = True
            total += part
    return total if found else None


def _job_files(video_id):
    if not video_id:
        return []
    prefix = f"{video_id}"
    try:
        names = os.listdir(DOWNLOAD_DIR)
    except OSError:
        return []
    return [
        os.path.join(DOWNLOAD_DIR, name)
        for name in names
        if name.startswith(prefix)
    ]


def _cleanup_download(video_id):
    for path in _job_files(video_id):
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass


# === Serve File ===
@app.route('/download/<video_id>')
def download_file(video_id):
    if not video_id or any(char not in "0123456789abcdef-" for char in video_id.lower()):
        return "File expired or missing", 410

    file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")

    if not os.path.exists(file_path):
        return "File expired or missing", 410

    @after_this_request
    def remove_file(response):
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
                app.logger.info(f"Removed served file: {file_path}")
        except Exception as e:
            app.logger.warning(f"Cleanup failed: {e}")
        return response

    return send_file(file_path, as_attachment=True)


# === misc routes ===
@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/dmca')
def dmca():
    return render_template('dmca.html')

@app.route('/sitemap.xml')
def sitemap():
    return send_file(os.path.join('static', 'sitemap.xml'))

@app.route('/robots.txt')
def robots():
    return send_file(os.path.join('static', 'robots.txt'))

@app.route('/favicon.ico')
def favicon():
    return send_file(os.path.join('static', 'favicon.png'), mimetype='image/png')


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
