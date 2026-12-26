import os
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests
from pytubefix import YouTube

# Render Environment Variables me BOT_TOKEN set karein
BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
BASE_URL = f"https://api.telegram.org/bot{BOT_TOKEN}"

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

FORMATS = ["Audio", "144p", "240p", "360p", "480p", "720p", "1080p", "1440p", "2160p"]
user_links = {}


class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running!")

    def log_message(self, format, *args):
        pass


def start_health_server():
    port = int(os.getenv("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthCheckHandler)
    print(f"Health server running on port {port}")
    server.serve_forever()


def send_message(chat_id, text):
    url = f"{BASE_URL}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    requests.post(url, json=payload, timeout=30)


def send_download_options(chat_id, keyboard):
    url = f"{BASE_URL}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": "Select format:",
        "reply_markup": {
            "keyboard": keyboard,
            "resize_keyboard": True,
            "one_time_keyboard": True,
        },
    }
    requests.post(url, json=payload, timeout=30)


def send_audio(chat_id, file_path):
    url = f"{BASE_URL}/sendAudio"
    with open(file_path, "rb") as audio_file:
        requests.post(url, data={"chat_id": chat_id}, files={"audio": audio_file}, timeout=120)


def send_video(chat_id, file_path):
    url = f"{BASE_URL}/sendVideo"
    with open(file_path, "rb") as video_file:
        requests.post(url, data={"chat_id": chat_id}, files={"video": video_file}, timeout=120)


def safe_remove(file_path):
    if file_path and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError as e:
            print(f"File delete error ({file_path}): {e}")


def handle_link(chat_id, text):
    yt = YouTube(text)
    if len(yt.streams) == 0:
        send_message(chat_id, "Cannot download this video.")
        return

    user_links[chat_id] = text
    keyboard = [[{"text": "Audio"}]]

    for res in FORMATS[1:]:
        if yt.streams.filter(res=res):
            keyboard.append([{"text": res}])

    send_download_options(chat_id, keyboard)


def handle_download(chat_id, selected_format):
    link = user_links.get(chat_id)
    if not link:
        send_message(chat_id, "Please send a YouTube link first.")
        return

    send_message(chat_id, f"Downloading {selected_format}... please wait.")

    input_audio = None
    input_video = None
    output_media = None

    try:
        yt = YouTube(link)
        safe_title = re.sub(r"[^a-zA-Z0-9 ]", "", yt.title).strip() or "video"
        prefix = os.path.join(DOWNLOAD_DIR, f"{chat_id}_{safe_title}")

        input_audio = f"{prefix}_audio"
        audio_stream = (
            yt.streams.filter(abr="128kbps").first()
            or yt.streams.filter(only_audio=True).first()
        )
        audio_stream.download(filename=input_audio)

        if selected_format == "Audio":
            output_media = f"{prefix}.mp3"
            subprocess.run(
                ["ffmpeg", "-i", input_audio, output_media, "-y"],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            size_mb = round(os.path.getsize(output_media) / (1024 * 1024), 2)

            if size_mb > 50:
                send_message(chat_id, f"File size ({size_mb} MB) Telegram ke 50 MB limit se badi hai.")
            else:
                send_audio(chat_id, output_media)
        else:
            input_video = f"{prefix}_video"
            video_stream = yt.streams.filter(res=selected_format).first()
            if not video_stream:
                send_message(chat_id, f"{selected_format} available nahi hai.")
                return

            video_stream.download(filename=input_video)
            output_media = f"{prefix}_{selected_format}.mp4"

            subprocess.run(
                ["ffmpeg", "-i", input_video, "-i", input_audio, "-c", "copy", output_media, "-y"],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            size_mb = round(os.path.getsize(output_media) / (1024 * 1024), 2)

            if size_mb > 50:
                send_message(chat_id, f"File size ({size_mb} MB) Telegram ke 50 MB limit se badi hai.")
            else:
                send_video(chat_id, output_media)

    except Exception as e:
        print(f"Download error for {chat_id}: {e}")
        send_message(chat_id, "Download ya conversion me error aaya. Dobara try karein.")
    finally:
        safe_remove(input_audio)
        safe_remove(input_video)
        safe_remove(output_media)


def read_msg(offset):
    resp = requests.get(f"{BASE_URL}/getUpdates", params={"offset": offset, "timeout": 20}, timeout=30)
    data = resp.json()

    if not data.get("ok"):
        print("Telegram API error:", data)
        return offset

    for update in data.get("result", []):
        offset = update["update_id"] + 1
        message = update.get("message", {})
        text = message.get("text")
        chat_id = message.get("chat", {}).get("id")

        if not text or not chat_id:
            continue

        print(f"[{chat_id}]: {text}")

        if text in FORMATS:
            handle_download(chat_id, text)
        elif "youtube.com" in text or "youtu.be" in text:
            try:
                handle_link(chat_id, text)
            except Exception as e:
                print(f"Link error: {e}")
                send_message(chat_id, "Invalid YouTube link ya video accessible nahi hai.")
        else:
            send_message(chat_id, "Kripya ek valid YouTube link bhejein.")

    return offset


if __name__ == "__main__":
    threading.Thread(target=start_health_server, daemon=True).start()

    print("Bot started...")
    current_offset = 0
    while True:
        try:
            current_offset = read_msg(current_offset)
        except Exception as e:
            print(f"Polling error: {e}")
            time.sleep(3)
        time.sleep(1)
