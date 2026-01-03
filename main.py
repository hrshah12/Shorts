import os, json, asyncio, random, requests, numpy as np, io, re
import base64, pickle

from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip,
    CompositeAudioClip, concatenate_audioclips, vfx
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

from series_manager import (
    pick_category, is_banned, is_repeated, register_topic
)
from analytics import log_upload

# ======================================================
# SETTINGS
# ======================================================
VIDEO_SIZE = (1080, 1920)
FPS = 30
BITRATE = "10M"
MAX_DURATION = 58.0
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ======================================================
# ENV
# ======================================================
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

if not GEMINI_KEY or not TOKEN_JSON:
    raise RuntimeError("❌ Missing env vars")

client = genai.Client(api_key=GEMINI_KEY)
PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

USED_IMAGES_FILE = os.path.join(BASE_DIR, "used_images.json")

# ======================================================
# HELPERS
# ======================================================
def load_json(p, d):
    if not os.path.exists(p):
        return d
    return json.load(open(p))

def save_json(p, d):
    json.dump(d, open(p, "w"), indent=2)

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    t = re.sub(r"^\s*(one|two|three|\d+)[\.\:\)]\s*", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()

# ======================================================
# IMAGE FETCH (HARD UNIQUE)
# ======================================================
def fetch_image(query, used_in_video):
    used_global = set(load_json(USED_IMAGES_FILE, []))

    def try_pexels():
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 15, "orientation": "portrait"},
            timeout=10
        )
        if r.status_code != 200:
            return None
        photos = r.json().get("photos", [])
        random.shuffle(photos)
        for p in photos:
            pid = f"pexels_{p['id']}"
            if pid not in used_global and pid not in used_in_video:
                used_global.add(pid)
                used_in_video.add(pid)
                save_json(USED_IMAGES_FILE, list(used_global))
                return requests.get(p["src"]["large2x"], timeout=10).content
        return None

    img = try_pexels()
    if img:
        return img

    # fallback
    fallback = Image.new("RGB", VIDEO_SIZE, (15,15,15))
    buf = io.BytesIO()
    fallback.save(buf, format="JPEG")
    return buf.getvalue()

# ======================================================
# IMAGE PROCESSING
# ======================================================
def cinematic_image(image_bytes):
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    if w / h > target:
        nw = int(h * target)
        img = img.crop(((w-nw)//2, 0, (w+nw)//2, h))
    else:
        nh = int(w / target)
        img = img.crop((0, (h-nh)//2, w, (h+nh)//2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.35)
    img = ImageEnhance.Color(img).enhance(0.75)

    mask = Image.new("L", VIDEO_SIZE, 255)
    d = ImageDraw.Draw(mask)
    d.ellipse([-600,-800,1680,2720], fill=0)
    mask = mask.filter(ImageFilter.GaussianBlur(320))
    img.paste((0,0,0), (0,0), mask)

    return np.array(img)

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    t = clean_text(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(
        text=t,
        voice="en-US-GuyNeural",
        rate="+16%",
        pitch="-4Hz"
    )
    await tts.save(out)

# ======================================================
# SUBTITLES
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0))
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 88
        )

        idx = min(int((t/duration)*len(words)), len(words)-1)
        word = words[idx].upper()

        box = d.textbbox((0,0), word, font=font)
        x = (VIDEO_SIZE[0] - (box[2]-box[0])) // 2
        y = int(VIDEO_SIZE[1] * 0.58)

        d.text((x+4,y+4), word, font=font, fill=(20,20,20))
        d.text((x,y), word, font=font, fill=(255,255,255))
        return np.array(img)

    return VideoClip(make_frame, duration=duration).fx(
        vfx.mask_color, color=[0,0,0], thr=10
    )

# ======================================================
# MAIN
# ======================================================
async def run():
    category = pick_category()

    # topic generation loop
    topic = None
    for _ in range(6):
        candidate = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=f"Give ONE real historical or scientific topic about {category}. No fiction."
        ).text.strip()

        if not is_banned(candidate) and not is_repeated(candidate):
            topic = candidate
            break

    if not topic:
        raise RuntimeError("❌ Topic generation failed")

    prompt = f"""
You are a documentary filmmaker.
Write a 45s cinematic story.
No lists. No numbering. No planning text.
Each scene one sentence.
End with a strong conclusion.

Topic: {topic}
"""

    data = json.loads(
        client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
            config={"response_mime_type":"application/json"}
        ).text
    )

    used_in_video = set()
    clips = []

    for i, scene in enumerate(data["scenes"]):
        audio_p = f"scene_{i}.mp3"
        await generate_voice(scene["narration"], audio_p)
        audio = AudioFileClip(audio_p)

        img_bytes = fetch_image(
            topic + " " + " ".join(scene["keywords"]),
            used_in_video
        )
        frame = cinematic_image(img_bytes)

        base = ImageClip(frame).set_duration(audio.duration)
        subs = subtitle_clip(scene["narration"], audio.duration)

        clips.append(
            CompositeVideoClip([base, subs]).set_audio(audio)
        )

    video = concatenate_videoclips(clips, method="compose")
    video = video.subclip(0, min(video.duration, MAX_DURATION))

    out = "shorts_final.mp4"
    video.write_videofile(out, fps=FPS, bitrate=BITRATE)

    yt = build(
        "youtube", "v3",
        credentials=pickle.loads(base64.b64decode(TOKEN_JSON))
    )

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet":{
                "title":"🧠 "+data["title"],
                "description":data["description"]+"\n\n#shorts #education #history",
                "categoryId":"28"
            },
            "status":{"privacyStatus":"public"}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    register_topic(topic)
    log_upload(data["title"], category, video.duration)

    print(f"🚀 Uploaded | {category} | {topic}")

if __name__ == "__main__":
    asyncio.run(run())
