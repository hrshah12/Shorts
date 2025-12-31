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
# GLOBAL SETTINGS (SHORTS LOCK)
# ======================================================
VIDEO_SIZE = (1080, 1920)
FPS = 30
BITRATE = "10M"
MAX_SHORT_DURATION = 58.0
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
# SYSTEM ROLE (ANTI-CREEPYPASTA LOCK)
# ======================================================
SYSTEM_PROMPT = """
You are a professional documentary filmmaker and science communicator.

RULES:
- Only real-world topics
- Only science, engineering, biology, history, or nature
- Educational, serious tone

FORBIDDEN:
- Fiction
- Horror stories
- Creepypasta
- Slender Man
- Ghosts, demons, aliens as fantasy

Everything must be factual and educational.
"""

# ======================================================
# TOPIC CATEGORIES (GOLD STANDARD)
# ======================================================
TOPICS = {
    "deep_ocean": {
        "description": "Deep ocean pressure, darkness, bioluminescence, survival",
        "visual_bias": "cinematic underwater deep sea"
    },
    "human_body": {
        "description": "Human body microscopic biology, organs, nerves, DNA",
        "visual_bias": "microscopic medical imaging macro"
    },
    "human_engineering": {
        "description": "Human engineering marvels and complex machines",
        "visual_bias": "cinematic engineering macro detail"
    },
    "human_history": {
        "description": "Ancient and modern human history and lost technology",
        "visual_bias": "historical reconstruction cinematic"
    }
}

KEYWORDS_COLOR = {
    "red": {"death","danger","pressure","collapse","failure"},
    "yellow": {"signal","energy","system","structure","ancient"}
}

# ======================================================
# JSON SCHEMA (STRICT SEPARATION)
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
                    "visual": {"type": "STRING"},
                    "keywords": {
                        "type": "ARRAY",
                        "items": {"type": "STRING"}
                    }
                },
                "required": ["narration","visual","keywords"]
            }
        }
    },
    "required": ["title","description","scenes"]
}

# ======================================================
# HELPERS
# ======================================================
def clean_text(text: str) -> str:
    # Remove SSML or hallucinated tags
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[[^\]]+\]", "", text)
    text = re.sub(r"\(.*?\)", "", text)

    # Normalize smart quotes & dashes (TTS-safe)
    replacements = {
        "“": '"', "”": '"',
        "‘": "'", "’": "'",
        "—": "-", "–": "-",
        "…": "...",
        " ": " ",  # narrow no-break space
        "\u00a0": " "  # non-breaking space
    }

    for bad, good in replacements.items():
        text = text.replace(bad, good)

    # Collapse extra whitespace
    text = re.sub(r"\s+", " ", text)

    return text.strip()

def get_fallback():
    path = os.path.join(BASE_DIR, "auto_fallback.jpg")
    if not os.path.exists(path):
        Image.new("RGB", VIDEO_SIZE, (10, 10, 10)).save(path)
    return path

FALLBACK_PATH = get_fallback()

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
                "orientation": "vertical",
                "image_type": "photo",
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

    return open(FALLBACK_PATH, "rb").read()

async def generate_voice(narration, out):
    narration = clean_text(narration)
    pause = '<break time="600ms"/>'
    processed = narration.replace(".", ". " + pause)
    ssml = "<speak><prosody rate='+16%' pitch='-4Hz'>" + processed + "</prosody></speak>"
    await edge_tts.Communicate(ssml, "en-US-GuyNeural").save(out)

def loop_audio(audio, duration):
    if audio.duration >= duration:
        return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, duration)

def cinematic_image(raw):
    raw_path = os.path.join(BASE_DIR, "raw.png")
    proc_path = os.path.join(BASE_DIR, "processed.png")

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

    img.save(proc_path)
    return proc_path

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

        color = (255,255,255)
        if word.lower() in KEYWORDS_COLOR["red"]:
            color = (255,60,60)
        elif word.lower() in KEYWORDS_COLOR["yellow"]:
            color = (255,230,50)

        bbox = draw.textbbox((0,0), word, font=font)
        w = bbox[2] - bbox[0]
        pos = ((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]//2)

        draw.text((pos[0]+5,pos[1]+5), word, font=font, fill=(20,20,20))
        draw.text(pos, word, font=font, fill=color)
        return np.array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip = clip.fx(vfx.mask_color, color=[0,0,0], thr=10, s=5)
    return clip

# ======================================================
# MAIN PIPELINE
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    # Lock role
    client.models.generate_content(
        model="gemini-2.0-flash",
        contents=SYSTEM_PROMPT
    )

    category_key = random.choice(list(TOPICS.keys()))
    category = TOPICS[category_key]

    topic = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=(
            f"Give ONE real, mind-blowing fact about {category['description']}. "
            "Max 5 words."
        )
    ).text.strip()

    script_prompt = f"""
You are creating a short documentary.

Topic: {topic}
Category: {category['description']}

STYLE:
- Educational
- Serious
- Awe-inspiring

RULES:
- narration: spoken words only
- visual: what should be shown
- keywords: concrete search terms
- NO fiction
- NO SSML
- NO stage directions

VISUAL BIAS:
{category['visual_bias']}
"""

    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=script_prompt,
        config={
            "response_mime_type": "application/json",
            "response_schema": GENAI_SCHEMA
        }
    )

    data = json.loads(res.text)

    clips = []

    for i, scene in enumerate(data["scenes"]):
        audio_path = os.path.join(BASE_DIR, f"scene_{i}.mp3")
        await generate_voice(scene["narration"], audio_path)
        audio = AudioFileClip(audio_path)

        query = " ".join(scene["keywords"]) + " " + category["visual_bias"]
        img = cinematic_image(fetch_image(query))

        z1, z2 = random.uniform(1.0,1.02), random.uniform(1.15,1.25)
        base = ImageClip(img).set_duration(audio.duration)
        base = base.resize(lambda t: z1 + (z2-z1)*(t/audio.duration))

        subs = subtitle_clip(scene["narration"], audio.duration)
        clip = CompositeVideoClip([base, subs]).set_audio(audio)
        clips.append(clip)

    video = concatenate_videoclips(clips, method="compose")

    if video.duration > MAX_SHORT_DURATION:
        video = video.subclip(0, MAX_SHORT_DURATION)

    layers = [video.audio]
    for name, vol in [("background.mp3",0.08),("dark_drone.mp3",0.15)]:
        p = os.path.join(BASE_DIR, name)
        if os.path.exists(p):
            layers.append(loop_audio(AudioFileClip(p).volumex(vol), video.duration))

    video = video.set_audio(CompositeAudioClip(layers))

    out = os.path.join(BASE_DIR, "shorts_final.mp4")
    video.write_videofile(out, fps=FPS, bitrate=BITRATE,
                          codec="libx264", audio_codec="aac")

    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    youtube = build("youtube", "v3", credentials=creds)

    youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet":{
                "title": "🧠 " + data["title"],
                "description": data["description"] + "\n\n#shorts #science #education",
                "categoryId": "28"
            },
            "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    print("🚀 EDUCATIONAL SHORT UPLOADED")

if __name__ == "__main__":
    asyncio.run(run())
