from flask import Flask, render_template, request, redirect, send_file, flash, Response
import subprocess
import uuid
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from datetime import date
from collections import defaultdict

download_counts = defaultdict(int)  # store daily downloads

app = Flask(__name__)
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

@app.route('/', methods=['GET', 'POST'])
@limiter.limit("10 per minute")
def index():
    if request.method == 'POST':
        url = request.form.get('url')

        if not url:
            flash("Please enter a valid video URL.")
            return redirect('/')

        if "redgifs.com/users" in url:
            flash("Please make sure you paste the GIF link and not the user's profile link.")
            return redirect('/')

        if "pornhub.com" in url or "youtube.com" in url:
            flash("Please make sure you paste a RedGifs link. Sorry this site may cause legal issues.")
            return redirect('/')

        try:
            # Increment daily download counter
            today = str(date.today())
            download_counts[today] += 1

            # Unique filename (for headers only)
            video_id = str(uuid.uuid4())[:8]
            filename = f"download_{video_id}.mp4"

            # yt-dlp → ffmpeg pipeline (no temp files)
            command = (
                f"yt-dlp -f 'bv*[height<=720][fps<=30]+ba/b[height<=720][fps<=30]' -o - {url} "
                f"| ffmpeg -i pipe:0 "
                f"-vf \"scale='min(720,iw)':-2,fps=30\" "
                f"-c:v libx264 -preset ultrafast -crf 30 "
                f"-c:a aac -b:a 96k "
                f"-f mp4 pipe:1"
            )

            process = subprocess.Popen(command, stdout=subprocess.PIPE, shell=True)

            return Response(
                process.stdout,
                mimetype="video/mp4",
                headers={"Content-Disposition": f"attachment; filename={filename}"}
            )

        except Exception as e:
            app.logger.error(f"Error: {e}")
            flash(
                "Please make sure you copied the link from the RedGifs site.\n"
                "Press the \"RedGifs\" button on the reddit post\n"
                "Then once on the RedGifs site:\n"
                "- Press the 3 dots on the gif\n"
                "- Share\n"
                "- Copy Link"
            )
            return redirect('/')

    return render_template(
        'index.html',
        header_message="🏆 The only working RedGifs downloader - and it's FAST 😎",
        downloads_today=download_counts[str(date.today())]
    )

@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/dmca')
def dmca():
    return render_template('dmca.html')

@app.route('/sitemap.xml')
def sitemap():
    return send_file('static/sitemap.xml')

@app.route('/robots.txt')
def robots():
    return send_file('static/robots.txt')

# favicon redirect
@app.route('/favicon.ico')
def favicon():
    return send_file('static/favicon.png', mimetype='image/png')

if __name__ == '__main__':
    import os
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
