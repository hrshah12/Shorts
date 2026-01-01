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
# GLOBAL SETTINGS — SHORTS ONLY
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
# TOPIC LOCK (NO FICTION GUARANTEE)
# ======================================================
TOPICS = {
    "deep_ocean": {
        "desc": "deep ocean pressure abyssal zone bioluminescence survival",
        "bias": "cinematic underwater deep sea submarine"
    },
    "human_body": {
        "desc": "human body microscopic biology organs nervous system",
        "bias": "microscopic medical macro human anatomy evolution"
    },
    "engineering": {
        "desc": "complex human engineering machines infrastructure",
        "bias": "cinematic engineering macro industrial"
    },
    "history": {
        "desc": "ancient human history lost technology civilization",
        "bias": "historical reconstruction cinematic monuments Mythics"
    }
}

# ======================================================
# JSON SCHEMA (STRICT)
# ======================================================
GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "minItems": 5,
            "maxItems": 7,
            "items": {
                "type": "OBJECT",
                "properties": {
                    "narration": {"type": "STRING"},
                    "keywords": {
                        "type": "ARRAY",
                        "items": {"type": "STRING"}
                    }
                },
                "required": ["narration","keywords"]
            }
        }
    },
    "required": ["title","description","scenes"]
}

# ======================================================
# TEXT SANITIZATION (TTS SAFE)
# ======================================================
def clean_text(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[[^\]]+\]", "", text)
    text = re.sub(r"\(.*?\)", "", text)

    replacements = {
        "“": '"', "”": '"',
        "‘": "'", "’": "'",
        "—": "-", "–": "-",
        "…": "...",
        "\u00a0": " "
    }

    for k, v in replacements.items():
        text = text.replace(k, v)

    text = re.sub(r"\s+", " ", text)
    return text.strip()

# ======================================================
# FALLBACK IMAGE
# ======================================================
def get_fallback():
    path = os.path.join(BASE_DIR, "fallback.jpg")
    if not os.path.exists(path):
        Image.new("RGB", VIDEO_SIZE, (10,10,10)).save(path)
    return path

FALLBACK_IMAGE = get_fallback()

# ======================================================
# IMAGE FETCH
# ======================================================
def fetch_image(query):
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 1, "orientation": "portrait"},
            timeout=10
        )
        if r.status_code == 200 and r.json().get("photos"):
            return requests.get(
                r.json()["photos"][0]["src"]["large2x"], timeout=10
            ).content
    except:
        pass

    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY_KEY,
                "q": query,
                "image_type": "photo",
                "orientation": "vertical",
                "per_page": 3
            },
            timeout=10
        )
        if r.status_code == 200 and r.json().get("hits"):
            return requests.get(
                r.json()["hits"][0]["largeImageURL"], timeout=10
            ).content
    except:
        pass

    return open(FALLBACK_IMAGE, "rb").read()

# ======================================================
# VOICE — NO SSML (CRITICAL FIX)
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text)
    clean = clean.replace(". ", ".\n").replace("!", "!\n").replace("?", "?\n")

    tts = edge_tts.Communicate(
        text=clean,
        voice="en-US-GuyNeural",
        rate="+16%",
        pitch="-4Hz"
    )
    await tts.save(out)

# ======================================================
# AUDIO LOOP
# ======================================================
def loop_audio(audio, duration):
    if audio.duration >= duration:
        return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, duration)

# ======================================================
# IMAGE PROCESSING
# ======================================================
def cinematic_image(raw):
    raw_path = os.path.join(BASE_DIR, "raw.png")
    out_path = os.path.join(BASE_DIR, "processed.png")

    with open(raw_path, "wb") as f:
        f.write(raw)

    img = Image.open(raw_path).convert("RGB")
    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    if w/h > target:
        nw = int(h * target)
        img = img.crop(((w-nw)//2, 0, (w+nw)//2, h))
    else:
        nh = int(w / target)
        img = img.crop((0, (h-nh)//2, w, (h+nh)//2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.4)
    img = ImageEnhance.Color(img).enhance(0.7)

    mask = Image.new("L", VIDEO_SIZE, 255)
    d = ImageDraw.Draw(mask)
    d.ellipse([-500,-700,1580,2620], fill=0)
    mask = mask.filter(ImageFilter.GaussianBlur(280))
    img.paste((0,0,0), (0,0), mask)

    img.save(out_path)
    return out_path

# ======================================================
# SUBTITLES
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0))
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 90
            )
        except:
            font = ImageFont.load_default()

        idx = min(int(t / duration * len(words)), len(words)-1)
        word = words[idx].upper()

        bbox = draw.textbbox((0,0), word, font=font)
        w = bbox[2] - bbox[0]
        pos = ((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]//2)

        draw.text((pos[0]+5,pos[1]+5), word, font=font, fill=(20,20,20))
        draw.text(pos, word, font=font, fill=(255,255,255))
        return np.array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip = clip.fx(vfx.mask_color, color=[0,0,0], thr=10)
    return clip

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    category_key = random.choice(list(TOPICS.keys()))
    category = TOPICS[category_key]

    topic = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Give ONE real, mind-blowing fact about {category['desc']}. Max 5 words."
    ).text.strip()

    prompt = f"""
You are a professional documentary filmmaker.

RULES:
- Educational only
- No fiction, no horror
- narration = spoken words only
- keywords = visual search terms only

Topic: {topic}
Category: {category['desc']}
"""

    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=prompt,
        config={"response_mime_type":"application/json","response_schema":GENAI_SCHEMA}
    )

    data = json.loads(res.text)
    clips = []

    for i, scene in enumerate(data["scenes"]):
        audio_path = os.path.join(BASE_DIR, f"scene_{i}.mp3")
        await generate_voice(scene["narration"], audio_path)
        audio = AudioFileClip(audio_path)

        query = category["bias"] + " " + " ".join(scene["keywords"])
        img = cinematic_image(fetch_image(query))

        z1, z2 = random.uniform(1.05,1.08), random.uniform(1.18,1.25)
        base = ImageClip(img).set_duration(audio.duration)
        base = base.resize(lambda t: z1 + (z2-z1)*(t/audio.duration))

        subs = subtitle_clip(scene["narration"], audio.duration)
        clip = CompositeVideoClip([base, subs]).set_audio(audio)
        clips.append(clip)

    video = concatenate_videoclips(clips, method="compose")
    if video.duration > MAX_DURATION:
        video = video.subclip(0, MAX_DURATION)

    layers = [video.audio]
    for bg, vol in [("background.mp3",0.08),("dark_drone.mp3",0.15)]:
        p = os.path.join(BASE_DIR, bg)
        if os.path.exists(p):
            layers.append(loop_audio(AudioFileClip(p).volumex(vol), video.duration))

    video = video.set_audio(CompositeAudioClip(layers))

    out = os.path.join(BASE_DIR, "shorts_final.mp4")
    video.write_videofile(out, fps=FPS, bitrate=BITRATE,
                          codec="libx264", audio_codec="aac")

    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    yt = build("youtube", "v3", credentials=creds)

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet":{
                "title":"🧠 "+data["title"],
                "description":data["description"]+"\n\n#shorts #science #Shorts #Youtube #10M #Subscribe #Like",
                "categoryId":"28"
            },
            "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    print("🚀 SHORT UPLOADED SUCCESSFULLY")

if __name__ == "__main__":
    asyncio.run(run())


