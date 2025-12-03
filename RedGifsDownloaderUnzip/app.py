from flask import Flask, render_template, request, redirect, send_file, flash, after_this_request, jsonify
app = Flask(__name__) #for logs
import os
import yt_dlp
import uuid
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from datetime import date
from collections import defaultdict
import subprocess         # here
import time
import logging

logging.basicConfig(level=logging.INFO)    #custom logs
app.logger.setLevel(logging.INFO)          #here too

download_counts = defaultdict(int)  # store daily downloads

app.secret_key = 'your-secret-key'  # Needed for flashing messages

# Rate limiting to prevent abuse
limiter = Limiter(get_remote_address, app=app, default_limits=["10 per minute"])

# prevent bots looking for vulnerabilities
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

@app.route('/', methods=['GET'])
def index():
    return render_template(
        'index.html',
        header_message=" Fast downloads are back!⚡️ Larger downloads may take up to 20 seconds due to high traffic :) ",
        downloads_today=download_counts[str(date.today())]
    )

# AJAX endpoint that performs the download+compress and returns a file id
@app.route('/process', methods=['POST'])
@limiter.limit("10 per minute")
def process_download():
    data = request.form or request.get_json() or {}
    url = data.get('url') if isinstance(data, dict) else None
    # allow legacy form keys if fetch sends form data
    if not url:
        url = request.form.get('url')

    if not url:
        return jsonify({"status": "error", "message": "No URL provided"}), 400

    # quick validation checks
    if "redgifs.com/users" in url:
        return jsonify({"status": "error", "message": "Please make sure you paste the GIF link and not the user's profile link."}), 400

    if "pub.com" in url or "youtube.com" in url:
        return jsonify({"status": "error", "message": "Please make sure you paste a RedGifs link. Sorry this site may cause legal issues."}), 400

    def is_mobile_request():
        user_agent = request.headers.get('User-Agent', '').lower()
        mobile_indicators = [
            'mobile', 'android', 'iphone', 'ipad', 'ipod',
            'blackberry', 'webos', 'windows phone'
        ]
        return any(indicator in user_agent for indicator in mobile_indicators)

    try:
        app.logger.info("=== AJAX PROCESS STARTED ===")
        video_id = str(uuid.uuid4())
        temp_path = os.path.join(DOWNLOAD_DIR, f"{video_id}_temp.mp4")
        final_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")

        start_time = time.time()

        # Step 1: Download only
        ydl_opts_download = {
            'format': 'best[height<=720]/best[height<=1080]/best',
            'outtmpl': temp_path,
            'quiet': True,
            'no_warnings': True,
            'noprogress': True,
            'no_color': True,
        }

        with yt_dlp.YoutubeDL(ydl_opts_download) as ydl:
            ydl.download([url])

        # Step 2: Compress with FFmpeg if needed (same logic you used)
        if os.path.exists(temp_path):
            original_size = os.path.getsize(temp_path) / (1024 * 1024)  # MB

            if is_mobile_request():
                # Mobile path
                if original_size <= 12:
                    os.rename(temp_path, final_path)
                    final_size = original_size
                else:
                    subprocess.run([
                        'ffmpeg', '-i', temp_path,
                        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '32',
                        '-c:a', 'copy',
                        '-y', final_path
                    ], check=True)
                    final_size = os.path.getsize(final_path) / (1024 * 1024)
                    os.remove(temp_path)
            else:
                # Desktop path
                if original_size > 10:
                    ffmpeg_args = [
                        'ffmpeg', '-i', temp_path,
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
                    subprocess.run(ffmpeg_args, check=True)
                    if os.path.exists(final_path):
                        final_size = os.path.getsize(final_path) / (1024 * 1024)
                        os.remove(temp_path)
                    else:
                        raise Exception("FFmpeg failed to create output file")
                else:
                    os.rename(temp_path, final_path)
                    final_size = original_size

            end_time = time.time()
            download_time = end_time - start_time

            app.logger.info("📊 DOWNLOAD COMPLETE")
            app.logger.info(f"   ⏱️  Time: {download_time:.1f}s")
            app.logger.info(f"   📁 Size: {original_size:.1f}MB → {final_size:.1f}MB")
            app.logger.info(f"   📱 Mobile: {is_mobile_request()}")
            app.logger.info(f"   🔗 URL: {url}")
            app.logger.info("─" * 50)

            # Count and return the file id for frontend to call /download/<id>
            download_counts[str(date.today())] += 1

            return jsonify({"status": "ready", "file_id": video_id}), 200
        else:
            raise Exception("Download failed: output file not found.")

    except Exception as e:
        app.logger.error("❌ PROCESS FAILED")
        app.logger.error(str(e))
        import traceback
        app.logger.error(traceback.format_exc())
        return jsonify({"status": "error", "message": "Processing failed. Please try again later."}), 500

# Serve the completed file and remove it after sending
@app.route('/download/<video_id>')
def download_file(video_id):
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

# favicon redirect
@app.route('/favicon.ico')
def favicon():
    return send_file(os.path.join('static', 'favicon.png'), mimetype='image/png')

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)



