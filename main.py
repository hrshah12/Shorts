import os, json, asyncio, random, requests, numpy as np, re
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
    raise RuntimeError("❌ Missing GEMINI_KEY or TOKEN_JSON")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

USED_IMAGES_FILE = "used_images.json"
FALLBACK_IMAGE = "fallback.jpg"

# ======================================================
# HELPERS
# ======================================================
def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    return re.sub(r"\s+", " ", t).strip()

def extract_json(text):
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group())
    except:
        return None

# ======================================================
# CATEGORIES
# ======================================================
TOPICS = {
    "history": {
        "desc": "real historical events wars civilizations",
        "bias": "historical archive documentary war"
    },
    "engineering": {
        "desc": "engineering marvels machines infrastructure",
        "bias": "engineering industrial cinematic"
    },
    "human_body": {
        "desc": "human body biology organs systems",
        "bias": "microscopic anatomy medical"
    },
    "deep_ocean": {
        "desc": "deep ocean abyss pressure bioluminescence",
        "bias": "underwater deep sea cinematic"
    }
}

# ======================================================
# IMAGE FETCH (DEDUPED)
# ======================================================
def fetch_image(query):
    used = set(json.load(open(USED_IMAGES_FILE))) if os.path.exists(USED_IMAGES_FILE) else set()

    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 10, "orientation": "portrait"},
            timeout=10
        )
        for p in r.json().get("photos", []):
            pid = f"pexels_{p['id']}"
            if pid not in used:
                used.add(pid)
                json.dump(list(used), open(USED_IMAGES_FILE, "w"))
                return requests.get(p["src"]["large2x"]).content
    except:
        pass

    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={"key": PIXABAY_KEY, "q": query, "orientation": "vertical", "per_page": 10},
            timeout=10
        )
        for h in r.json().get("hits", []):
            pid = f"pixabay_{h['id']}"
            if pid not in used:
                used.add(pid)
                json.dump(list(used), open(USED_IMAGES_FILE, "w"))
                return requests.get(h["largeImageURL"]).content
    except:
        pass

    return open(FALLBACK_IMAGE, "rb").read()

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(
        clean,
        voice="en-US-GuyNeural",
        rate="+16%",
        pitch="-4Hz"
    )
    await tts.save(out)

# ======================================================
# IMAGE PROCESSING
# ======================================================
def cinematic_image(raw):
    open("raw.png", "wb").write(raw)
    img = Image.open("raw.png").convert("RGB")
    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    if w / h > target:
        nw = int(h * target)
        img = img.crop(((w - nw) // 2, 0, (w + nw) // 2, h))
    else:
        nh = int(w / target)
        img = img.crop((0, (h - nh) // 2, w, (h + nh) // 2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img.save("processed.png")
    return "processed.png"

# ======================================================
# SUBTITLES (LOWER THIRD)
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 85
        )
        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        w = d.textbbox((0, 0), word, font=font)[2]
        x = (VIDEO_SIZE[0] - w) // 2
        y = int(VIDEO_SIZE[1] * 0.65)
        d.text((x + 4, y + 4), word, font=font, fill=(0, 0, 0))
        d.text((x, y), word, font=font, fill=(255, 255, 255))
        return np.array(img)

    return VideoClip(make_frame, duration=duration).fx(
        vfx.mask_color, color=[0, 0, 0], thr=10
    )

# ======================================================
# AUDIO LOOP
# ======================================================
def loop_audio(audio, duration):
    if audio.duration >= duration:
        return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, duration)

# ======================================================
# SCRIPT (SAFE)
# ======================================================
def get_script(client, topic, category):
    prompt = f"""
Return ONLY valid JSON.

Structure:
{{"title":"","description":"","scenes":[{{"narration":"","keywords":[]}}]}}

Rules:
- Documentary style
- No numbering
- No lists
- No meta commentary

Topic: {topic}
Category: {category}
"""
    for _ in range(4):
        raw = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt
        ).text
        data = extract_json(raw)
        if isinstance(data, dict) and isinstance(data.get("scenes"), list):
            return data

    return {
        "title": topic,
        "description": f"A short documentary about {topic}.",
        "scenes": [
            {"narration": f"{topic} reshaped history.", "keywords": [topic]},
            {"narration": "Its impact continues today.", "keywords": ["impact"]}
        ]
    }

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    category_key = random.choice(list(TOPICS.keys()))
    category = TOPICS[category_key]

    topic = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Give one factual documentary topic about {category['desc']}."
    ).text.strip()

    data = get_script(client, topic, category["desc"])

    clips = []
    for i, scene in enumerate(data["scenes"]):
        audio_p = f"scene_{i}.mp3"
        await generate_voice(scene["narration"], audio_p)
        audio = AudioFileClip(audio_p)

        img = cinematic_image(
            fetch_image(category["bias"] + " " + " ".join(scene["keywords"]))
        )
        base = ImageClip(img).set_duration(audio.duration)
        subs = subtitle_clip(scene["narration"], audio.duration)

        clips.append(CompositeVideoClip([base, subs]).set_audio(audio))

    video = concatenate_videoclips(clips, method="compose")
    video = video.subclip(0, min(video.duration, MAX_DURATION))

    # 🎵 MUSIC LAYERS (RESTORED)
    layers = [video.audio]

    if os.path.exists("background.mp3"):
        layers.append(loop_audio(
            AudioFileClip("background.mp3").volumex(0.07),
            video.duration
        ))

    if os.path.exists("dark_drone.mp3"):
        layers.append(loop_audio(
            AudioFileClip("dark_drone.mp3").volumex(0.12),
            video.duration
        ))

    video = video.set_audio(CompositeAudioClip(layers))

    out = "shorts_final.mp4"
    video.write_videofile(
        out, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac"
    )

    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    yt = build("youtube", "v3", credentials=creds)

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": "🧠 " + data["title"],
                "description": data["description"] + "\n\n#shorts #education #science",
                "categoryId": "28"
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    print("🚀 SHORT UPLOADED WITH MUSIC")

if __name__ == "__main__":
    asyncio.run(run())
