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
# ENV VARS
# ======================================================
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

if not GEMINI_KEY or not TOKEN_JSON:
    raise RuntimeError("❌ Missing GEMINI_KEY or TOKEN_JSON")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

# ======================================================
# FILES
# ======================================================
USED_TOPICS_FILE = "used_topics.json"
USED_IMAGES_FILE = "used_images.json"
COOLDOWN_FILE = "category_cooldowns.json"

# ======================================================
# HELPERS
# ======================================================
def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r") as f:
        return json.load(f)

def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f)

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    return re.sub(r"\s+", " ", t).strip()

# ======================================================
# CATEGORIES
# ======================================================
TOPICS = {
    "deep_ocean": {
        "desc": "deep ocean pressure abyssal zone bioluminescence survival",
        "bias": "cinematic underwater deep sea abyssal"
    },
    "human_body": {
        "desc": "human body biology organs nervous system",
        "bias": "microscopic medical macro anatomy"
    },
    "engineering": {
        "desc": "complex human engineering infrastructure machines",
        "bias": "cinematic engineering industrial macro"
    },
    "history": {
        "desc": "ancient human history lost technology civilization",
        "bias": "historical ruins excavation artifact"
    },
    "wars": {
        "desc": "real wars history causes consequences battles",
        "bias": "historical war archive battlefield"
    }
}

# ======================================================
# IMAGE FETCH (ZERO REPEAT)
# ======================================================
def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))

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
                save_json(USED_IMAGES_FILE, list(used))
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
                save_json(USED_IMAGES_FILE, list(used))
                return requests.get(h["largeImageURL"]).content
    except:
        pass

    return open("fallback.jpg", "rb").read()

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(clean, voice="en-US-GuyNeural", rate="+16%", pitch="-4Hz")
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
    img = ImageEnhance.Contrast(img).enhance(1.4)
    img = ImageEnhance.Color(img).enhance(0.7)
    img.save("processed.png")
    return "processed.png"

# ======================================================
# SUBTITLES (LOWER THIRD SAFE)
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 85)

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
# SAFE GEMINI SCRIPT GENERATION
# ======================================================
def get_valid_script(client, prompt):
    for _ in range(4):
        res = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt
        ).text.strip()

        try:
            data = json.loads(res)
            if isinstance(data, dict) and "scenes" in data and isinstance(data["scenes"], list):
                return data
        except:
            pass

    raise RuntimeError("❌ Gemini failed to return valid JSON with scenes")

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    category_key = random.choice(list(TOPICS.keys()))
    category = TOPICS[category_key]

    topic = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Give ONE real factual topic about {category['desc']}."
    ).text.strip()

    prompt = f"""
You are a professional documentary filmmaker.

RULES:
- Educational only
- No lists
- No numbering
- narration = spoken words
- keywords = visual search terms

Topic: {topic}
Category: {category['desc']}

Return strict JSON.
"""

    data = get_valid_script(client, prompt)

    clips = []
    for i, scene in enumerate(data["scenes"]):
        audio_p = f"scene_{i}.mp3"
        await generate_voice(scene["narration"], audio_p)
        audio = AudioFileClip(audio_p)

        img = cinematic_image(fetch_image(category["bias"] + " " + " ".join(scene["keywords"])))
        base = ImageClip(img).set_duration(audio.duration)
        subs = subtitle_clip(scene["narration"], audio.duration)

        clips.append(CompositeVideoClip([base, subs]).set_audio(audio))

    video = concatenate_videoclips(clips, method="compose")
    video = video.subclip(0, min(video.duration, MAX_DURATION))

    out = "shorts_final.mp4"
    video.write_videofile(out, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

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

    print("🚀 SHORT UPLOADED SUCCESSFULLY")

if __name__ == "__main__":
    asyncio.run(run())
