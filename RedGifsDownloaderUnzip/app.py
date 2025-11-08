from flask import Flask, render_template, request, redirect, send_file, flash, after_this_request
import os
import yt_dlp
import uuid
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from datetime import date
from collections import defaultdict
import subprocess         # here
from flask import request #for mobile force compress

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

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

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

        if "pornhub.com" in url or "youtube.com" in url:  # ← Fixed: removed extra space
            flash("Please make sure you paste a RedGifs link. Sorry this site may cause legal issues.")
            return redirect('/')

        output_template = None
        
        try:
            video_id = str(uuid.uuid4())
            output_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")
            
            # More flexible format selection
            ydl_opts = {
                'format': 'best[height<=1080]',  # Just limit to 1080p max
                'outtmpl': output_path,
                'quiet': True,
                'no_warnings': True,
                'noprogress': True,
            }
            
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
            
            if os.path.exists(output_path):
                output_template = output_path
                today = str(date.today())
                download_counts[today] += 1
                
                return send_file(output_template, as_attachment=True)
            else:
                raise Exception("Download failed: output file not found.")

            @after_this_request
            def cleanup(response):
                try:
                    if output_template and os.path.exists(output_template):
                        os.remove(output_template)
                except Exception as cleanup_error:
                    app.logger.warning(f"Cleanup failed: {cleanup_error}")
                return response

            return send_file(output_template, as_attachment=True)

        except Exception as e:
            import traceback
            app.logger.error(traceback.format_exc())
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
        header_message=" Please wait up to 8 seconds depending on internet speed. Due to increase in users my site has slowed down a little and I'm working on a fix. Thank you and enjoy :) ",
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


