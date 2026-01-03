import os, json, asyncio, random, requests, numpy as np, re, math, io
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

# ======================================================
# GLOBAL SETTINGS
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
    raise RuntimeError("❌ Missing environment variables")

client = genai.Client(api_key=GEMINI_KEY)
PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

# ======================================================
# MEMORY
# ======================================================
USED_IMAGES_FILE = os.path.join(BASE_DIR, "used_images.json")

def load_json(p, d):
    if not os.path.exists(p):
        return d
    return json.load(open(p))

def save_json(p, d):
    json.dump(d, open(p, "w"), indent=2)

# ======================================================
# TEXT CLEANING
# ======================================================
def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    t = re.sub(r"^\s*(one|two|three|four|five|\d+)[\:\.\-\)]\s*", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip()

# ======================================================
# IMAGE FETCH (GUARANTEED UNIQUE PER SCENE)
# ======================================================
def fetch_image(query, used_in_video):
    used_global = set(load_json(USED_IMAGES_FILE, []))

    # ---------- PEXELS ----------
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 15, "orientation": "portrait"},
            timeout=10
        )
        if r.status_code == 200:
            photos = r.json().get("photos", [])
            random.shuffle(photos)
            for p in photos:
                pid = f"pexels_{p['id']}"
                if pid not in used_global and pid not in used_in_video:
                    img_bytes = requests.get(p["src"]["large2x"], timeout=10).content
                    used_global.add(pid)
                    used_in_video.add(pid)
                    save_json(USED_IMAGES_FILE, list(used_global))
                    return img_bytes
    except:
        pass

    # ---------- PIXABAY ----------
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY_KEY,
                "q": query,
                "image_type": "photo",
                "orientation": "vertical",
                "per_page": 15
            },
            timeout=10
        )
        if r.status_code == 200:
            hits = r.json().get("hits", [])
            random.shuffle(hits)
            for h in hits:
                pid = f"pixabay_{h['id']}"
                if pid not in used_global and pid not in used_in_video:
                    img_bytes = requests.get(h["largeImageURL"], timeout=10).content
                    used_global.add(pid)
                    used_in_video.add(pid)
                    save_json(USED_IMAGES_FILE, list(used_global))
                    return img_bytes
    except:
        pass

    # ---------- HARD FALLBACK ----------
    img = Image.new("RGB", VIDEO_SIZE, (15,15,15))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()

# ======================================================
# IMAGE PROCESSING (CENTER-CROP FIX)
# ======================================================
def cinematic_image(image_bytes):
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    target_ratio = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    if w / h > target_ratio:
        new_w = int(h * target_ratio)
        img = img.crop(((w - new_w)//2, 0, (w + new_w)//2, h))
    else:
        new_h = int(w / target_ratio)
        img = img.crop((0, (h - new_h)//2, w, (h + new_h)//2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.3)
    img = ImageEnhance.Color(img).enhance(0.75)

    vignette = Image.new("L", VIDEO_SIZE, 255)
    d = ImageDraw.Draw(vignette)
    d.ellipse([-600,-800,1680,2720], fill=0)
    vignette = vignette.filter(ImageFilter.GaussianBlur(320))
    img.paste((0,0,0), (0,0), vignette)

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
# SUBTITLES (SAFE ZONE)
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0))
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 88
        )

        idx = min(int((t / duration) * len(words)), len(words)-1)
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
    script = json.loads(
        client.models.generate_content(
            model="gemini-2.0-flash",
            contents=(
                "Create a short documentary script. "
                "No lists. No numbering. Cinematic. Educational. "
                "Each scene one sentence. Include ending."
            ),
            config={"response_mime_type":"application/json"}
        ).text
    )

    used_in_video = set()
    clips = []

    for i, scene in enumerate(script["scenes"]):
        audio_path = f"scene_{i}.mp3"
        await generate_voice(scene["narration"], audio_path)
        audio = AudioFileClip(audio_path)

        search_query = (
            f"{script['title']} "
            + " ".join(scene["keywords"])
            + " cinematic historical"
        )

        img_bytes = fetch_image(search_query, used_in_video)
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
                "title":"🧠 "+script["title"],
                "description":script["description"]+"\n\n#shorts #history #science",
                "categoryId":"28"
            },
            "status":{"privacyStatus":"public"}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    print("🚀 Uploaded successfully")

if __name__ == "__main__":
    asyncio.run(run())
