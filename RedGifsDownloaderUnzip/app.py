from flask import Flask, render_template, request, redirect, send_file, flash, after_this_request
app = Flask(__name__) #for logs
import os
import yt_dlp
import uuid
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from datetime import date
from collections import defaultdict
import subprocess         # here
from flask import request #for mobile force compress
import time
import logging

logging.basicConfig(level=logging.INFO)    #custom logs
app.logger.setLevel(logging.INFO)          #here too

download_counts = defaultdict(int)  # store daily downloads

# app = Flask(__name__)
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
        print("=== POST REQUEST RECEIVED ===")
        print(f"=== URL: {request.form.get('url')} ===")
        

        if not url:
            flash("Please enter a valid video URL.")
            return redirect('/')

        if "redgifs.com/users" in url:
            flash("Please make sure you paste the GIF link and not the user's profile link.")
            return redirect('/')

        if "pub.com" in url or "youtube.com" in url:
            flash("Please make sure you paste a RedGifs link. Sorry this site may cause legal issues.")
            return redirect('/')

        output_template = None  # Initialize as None

        def is_mobile_request():
            user_agent = request.headers.get('User-Agent', '').lower()
            print(f"=== USER AGENT: {user_agent} ===")
            mobile_indicators = [
                'mobile', 'android', 'iphone', 'ipad', 'ipod',
                'blackberry', 'webos', 'windows phone'
            ]
            is_mobile = any(indicator in user_agent for indicator in mobile_indicators)
            print(f"=== IS MOBILE: {is_mobile} ===")  # Add this line
            return is_mobile

        try:
            print("=== DOWNLOAD STARTED ===")
            video_id = str(uuid.uuid4())
            temp_path = os.path.join(DOWNLOAD_DIR, f"{video_id}_temp.mp4")
            final_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")
            
            # Start timer
            start_time = time.time()
            print("=== STEP 1: DOWNLOADING ===")
            
            # Step 1: Download only
            ydl_opts_download = {
                'format': 'best[height<=720]/best[height<=1080]/best',  # Try 720p first, then 1080p, then anything
                'outtmpl': temp_path,
                'quiet': True,
                'no_warnings': True,
                'noprogress': True,
                'no_color': True,
            }
            
            with yt_dlp.YoutubeDL(ydl_opts_download) as ydl:
                ydl.download([url])
            
            # Step 2: Compress with direct FFmpeg call
            if os.path.exists(temp_path):
                # Get original file size
                original_size = os.path.getsize(temp_path) / (1024 * 1024)  # MB
                print(f"=== ORIGINAL SIZE: {original_size:.1f}MB ===")
                
                # MOBILE COMPRESSION LOGIC
                if is_mobile_request():
                    print("=== MOBILE USER - CHECKING FILE SIZE ===")
                    
                    # If file is reasonable size (<12MB), skip FFmpeg entirely
                    if original_size <= 12:
                        print("=== FILE SIZE OK - SKIPPING FFMPEG ===")
                        os.rename(temp_path, final_path)
                        final_size = original_size
                    else:
                        print("=== FILE TOO LARGE - LIGHT MOBILE COMPRESSION ===")
                        # Quick mobile compression for large files
                        subprocess.run([
                            'ffmpeg', '-i', temp_path,
                            '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '32',
                            '-c:a', 'copy',  # Don't re-encode audio = faster
                            '-y', final_path
                        ], check=True)
                        final_size = os.path.getsize(final_path) / (1024 * 1024)
                        os.remove(temp_path)  # Clean up temp file
                
                else:
                    # DESKTOP - Only compress if file is over 10MB
                    print("=== DESKTOP USER - CHECKING FILE SIZE ===")
                    
                    if original_size > 10:
                        print(f"=== FILE LARGE ({original_size:.1f}MB) - COMPRESSING ===")
                        # Desktop compression for large files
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
                        
                        # Run FFmpeg and capture output to see errors
                        try:
                            result = subprocess.run(ffmpeg_args, capture_output=True, text=True, check=True)
                            print("=== FFMPEG SUCCESS ===")
                        except subprocess.CalledProcessError as e:
                            print(f"=== FFMPEG FAILED ===")
                            print(f"Error: {e}")
                            print(f"Stderr: {e.stderr}")
                            raise
                        
                        # Now check if file was created
                        if os.path.exists(final_path):
                            final_size = os.path.getsize(final_path) / (1024 * 1024)
                            os.remove(temp_path)
                        else:
                            print("=== FFMPEG DID NOT CREATE OUTPUT FILE ===")
                            raise Exception("FFmpeg failed to create output file")
                    else:
                        print(f"=== FILE OK ({original_size:.1f}MB) - SKIPPING COMPRESSION ===")
                        # Just rename if file is under 10MB
                        os.rename(temp_path, final_path)
                        final_size = original_size  # Same size since no compression
                
                # Calculate final stats
                end_time = time.time()
                download_time = end_time - start_time
                
                # Clean, professional logging
                app.logger.info(f"📊 DOWNLOAD COMPLETE")
                app.logger.info(f"   ⏱️  Time: {download_time:.1f}s")
                app.logger.info(f"   📁 Size: {original_size:.1f}MB → {final_size:.1f}MB")
                app.logger.info(f"   📱 Mobile: {is_mobile_request()}")
                app.logger.info(f"   🔗 URL: {url}")
                app.logger.info("─" * 50)
                
                output_template = final_path
                today = str(date.today())
                download_counts[today] += 1
            else:
                raise Exception("Download failed: output file not found.")
        
            # Generate download URL and redirect to success page
            download_filename = f"{video_id}.mp4"
            download_url = f"/download/{download_filename}"
            return render_template('download_success.html',
                                  download_url=download_url,
                                  header_message="Download Ready! ⬇️",
                                  downloads_today=download_counts[str(date.today())])
        
        except Exception as e:
            end_time = time.time()
            download_time = end_time - start_time if 'start_time' in locals() else 0
            app.logger.error(f"❌ DOWNLOAD FAILED")
            app.logger.error(f"   🔗 URL: {url}")
            import traceback
            app.logger.error(traceback.format_exc())
            flash(
                "Please make sure you copied the link from the RedGifs site.\n"
                "Press the \"RedGifs\" button on the reddit post\n"
                "Then once on the RedGifs site:\n"
                "- Press the 3 dots on the gif\n"
                "- Share\n"
                "- Copy Link"
                "If you followed these steps and still see this. Try again in a few minutes as I am updating the site currently :/"
            )
            return redirect('/')

    return render_template(
        'index.html',
        header_message=" Fast downloads are back!⚡️ Larger downloads may take up to 20 seconds due to high traffic :) ",
        downloads_today=download_counts[str(date.today())]
    )
    
# success page download button
@app.route('/download/<filename>')
def download_file(filename):
    file_path = os.path.join(DOWNLOAD_DIR, filename)
    
    # Clean up after download
    @after_this_request
    def remove_file(response):
        try:
            if os.path.exists(file_path):
                os.remove(file_path)
        except Exception as e:
            app.logger.error(f"Error removing file {file_path}: {e}")
        return response
    
    return send_file(file_path, as_attachment=True)

# Add this route for success page
@app.route('/success')
def success():
    return render_template('download_success.html',
                         header_message="Download Ready! ⬇️",
                         downloads_today=download_counts[str(date.today())])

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


