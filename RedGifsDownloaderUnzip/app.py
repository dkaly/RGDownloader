from flask import Flask, render_template, request, redirect, send_file, flash
import os
import yt_dlp
import uuid

app = Flask(__name__)
app.secret_key = 'your-secret-key'  # Needed for flashing messages

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        url = request.form.get('url')

        if not url:
            flash("Please enter a valid video URL.")
            return redirect('/')

        try:
            video_id = str(uuid.uuid4())
            output_template = os.path.join(DOWNLOAD_DIR, f"{video_id}.mp4")

            ydl_opts = {
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/mp4',
                'outtmpl': output_template,
                'merge_output_format': 'mp4',
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])

            return send_file(output_template, as_attachment=True)

        except Exception as e:
            flash(f"Error: {str(e)}")
            return redirect('/')

    return render_template('index.html')

if __name__ == '__main__':
    import os
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
