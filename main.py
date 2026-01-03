import os, json, asyncio, random, requests, numpy as np, re, math
import base64, pickle
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip, vfx
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# ======================================================
# GLOBAL SETTINGS
# ======================================================
VIDEO_SIZE = (1080, 1920)  # 9:16
FPS = 30
BITRATE = "10M"
MAX_DURATION = 58.0
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ======================================================
# ENV
# ======================================================
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

client = genai.Client(api_key=GEMINI_KEY)
PEXELS_HEADERS = {"Authorization": PEXELS_KEY}

# ======================================================
# TEXT CLEANING
# ======================================================
def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"^\s*(one|two|three|four|five)\s*[:\-\.]?\s*", "", t, flags=re.I)
    t = re.sub(r"^\s*\d+\s*[:\-\.]?\s*", "", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()

# ======================================================
# AGGRESSIVE CENTER CROP (FIXED)
# ======================================================
def cinematic_image(raw_bytes):
    raw_path = "raw.jpg"
    out_path = "processed.jpg"

    with open(raw_path, "wb") as f:
        f.write(raw_bytes)

    img = Image.open(raw_path).convert("RGB")
    w, h = img.size
    target_ratio = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    img_ratio = w / h

    if img_ratio > target_ratio:
        # Image too wide → crop width
        new_w = int(h * target_ratio)
        x1 = (w - new_w) // 2
        img = img.crop((x1, 0, x1 + new_w, h))
    else:
        # Image too tall → crop height (bias upward!)
        new_h = int(w / target_ratio)
        y1 = int((h - new_h) * 0.35)  # 🔥 bias upward
        img = img.crop((0, y1, w, y1 + new_h))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)

    img = ImageEnhance.Contrast(img).enhance(1.35)
    img = ImageEnhance.Color(img).enhance(0.75)

    # Vignette
    mask = Image.new("L", VIDEO_SIZE, 255)
    d = ImageDraw.Draw(mask)
    d.ellipse([-400, -600, 1480, 2520], fill=0)
    mask = mask.filter(ImageFilter.GaussianBlur(260))
    img.paste((0, 0, 0), (0, 0), mask)

    img.save(out_path)
    return out_path

# ======================================================
# SUBTITLES — LOWER THIRD (FIXED)
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        draw = ImageDraw.Draw(img)

        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 88
        )

        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()

        bbox = draw.textbbox((0, 0), word, font=font)
        w = bbox[2] - bbox[0]

        x = (VIDEO_SIZE[0] - w) // 2
        y = int(VIDEO_SIZE[1] * 0.62)  # 🔥 LOWER THIRD SAFE ZONE

        draw.text((x + 5, y + 5), word, font=font, fill=(20, 20, 20))
        draw.text((x, y), word, font=font, fill=(255, 255, 255))

        return np.array(img)

    return VideoClip(make_frame, duration=duration).fx(
        vfx.mask_color, color=[0, 0, 0], thr=10
    )

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    text = clean_text(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(
        text=text,
        voice="en-US-GuyNeural",
        rate="+16%",
        pitch="-4Hz"
    )
    await tts.save(out)

# ======================================================
# IMAGE FETCH
# ======================================================
def fetch_image(query):
    r = requests.get(
        "https://api.pexels.com/v1/search",
        headers=PEXELS_HEADERS,
        params={"query": query, "per_page": 1, "orientation": "portrait"},
        timeout=10
    )
    if r.status_code == 200 and r.json().get("photos"):
        return requests.get(r.json()["photos"][0]["src"]["large2x"]).content

    return Image.new("RGB", VIDEO_SIZE, (10,10,10)).tobytes()

# ======================================================
# MAIN
# ======================================================
async def run():
    topic = "The Manhattan Project"

    scenes = [
        "In total secrecy, scientists raced against time to harness the atom.",
        "Entire cities were built overnight, hidden from the world.",
        "Brilliant minds worked under pressure never seen before.",
        "The power they unlocked would change history forever.",
        "In a single moment, the world entered the nuclear age.",
        "Even today, its consequences still shape humanity."
    ]

    clips = []

    for i, s in enumerate(scenes):
        audio_path = f"scene_{i}.mp3"
        await generate_voice(s, audio_path)
        audio = AudioFileClip(audio_path)

        raw = fetch_image("1940s nuclear laboratory archival black and white")
        img = cinematic_image(raw)

        base = ImageClip(img).set_duration(audio.duration)
        subs = subtitle_clip(s, audio.duration)

        clip = CompositeVideoClip([base, subs]).set_audio(audio)
        clips.append(clip)

    video = concatenate_videoclips(clips, method="compose")
    video = video.subclip(0, min(video.duration, MAX_DURATION))

    out = "shorts_final.mp4"
    video.write_videofile(out, fps=FPS, bitrate=BITRATE)

    yt = build("youtube", "v3", credentials=pickle.loads(base64.b64decode(TOKEN_JSON)))
    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": "🧠 The Manhattan Project",
                "description": "A short documentary.\n\n#shorts #history #education",
                "categoryId": "28"
            },
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    print("🚀 Uploaded successfully")

if __name__ == "__main__":
    asyncio.run(run())
