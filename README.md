# RGDownloader
rg-downloader.org

## Video Downloader Web Application
A full-stack web application that allows users to submit video URLs and download processed MP4 files through a fast, automated backend pipeline.

---

## Overview
This project is a browser-based video processing tool that converts online video URLs into downloadable MP4 files. It is designed with a Python backend and a lightweight JavaScript frontend, focusing on speed, reliability, and simplicity.
The system handles user input, processes media on the server, and returns a ready-to-download file through a seamless user experience.

---

## Features
- Paste-and-download workflow for video URLs
- Server-side media processing and conversion to MP4
- Audio + video merging into a single downloadable file
- Real-time request handling with status feedback
- Responsive frontend for mobile and desktop users
- Error handling for invalid or unsupported links

---

## Tech Stack
Backend:
- Python
- Flask
- yt-dlp
- FFmpeg
Frontend:
- HTML
- CSS
- JavaScript (Fetch API, DOM manipulation)
Deployment:
- Render.com

---

## Privacy & Security
- No user data is stored
- No API keys or external services
- Video processing is temporary
- All files are deleted after download
