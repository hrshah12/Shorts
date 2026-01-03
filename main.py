import os, json, asyncio, random, requests, numpy as np, re, hashlib, math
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
# MEMORY FILES
# ======================================================
TOPIC_TEXT_FILE = os.path.join(BASE_DIR, "used_topics.json")
TOPIC_EMB_FILE = os.path.join(BASE_DIR, "used_topic_embeddings.json")
IMAGE_CACHE_FILE = os.path.join(BASE_DIR, "used_images.json")

MAX_TOPIC_MEMORY = 200
MAX_IMAGE_MEMORY = 500
SIMILARITY_THRESHOLD = 0.82

BANNED_TOPICS = {"antikythera", "antikythera mechanism"}

# ======================================================
# UTILITIES
# ======================================================
def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r") as f:
        return json.load(f)

def save_json(path, data, cap=None):
    if cap and len(data) > cap:
        data = data[-cap:]
    with open(path, "w") as f:
        json.dump(data, f)

def normalize(text):
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", "", text)
    return re.sub(r"\s+", " ", text).strip()

def cosine(a, b):
    dot = sum(x*y for x,y in zip(a,b))
    na = math.sqrt(sum(x*x for x in a))
    nb = math.sqrt(sum(x*x for x in b))
    return dot / (na * nb)

# ======================================================
# SEMANTIC EMBEDDINGS (CORE)
# ======================================================
def embed_text(client, text):
    res = client.models.embed_content(
        model="models/embedding-001",
        content=text
    )
    return res["embedding"]

def is_semantic_repeat(new_emb, stored):
    for e in stored:
        if cosine(new_emb, e) > SIMILARITY_THRESHOLD:
            return True
    return False

# ======================================================
# CATEGORIES
# ======================================================
TOPICS = {
    "deep_ocean": {
        "desc": "deep ocean pressure abyssal zone bioluminescence survival",
        "bias": "cinematic underwater deep sea abyssal submarine"
    },
    "human_body": {
        "desc": "human body biology organs nervous system",
        "bias": "microscopic medical macro human anatomy cells"
    },
    "engineering": {
        "desc": "complex human engineering machines infrastructure",
        "bias": "cinematic engineering macro industrial machinery"
    },
    "history": {
        "desc": "ancient human history lost technology civilization",
        "bias": "archaeology excavation ruins artifact macro"
    }
}

# ======================================================
# JSON SCHEMA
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
                    "keywords": {"type": "ARRAY","items":{"type":"STRING"}}
                },
                "required": ["narration","keywords"]
            }
        }
    },
    "required": ["title","description","scenes"]
}

# ======================================================
# IMAGE FETCH (HARD DEDUP)
# ======================================================
def fetch_image(query):
    used = set(load_json(IMAGE_CACHE_FILE, []))

    def accept(id_, content):
        h = hashlib.md5(content).hexdigest()
        if id_ in used or h in used:
            return None
        used.add(id_)
        used.add(h)
        save_json(IMAGE_CACHE_FILE, list(used), MAX_IMAGE_MEMORY)
        return content

    try:
        r = requests.get("https://api.pexels.com/v1/search",
                         headers=PEXELS_HEADERS,
                         params={"query": query, "per_page": 15, "orientation": "portrait"},
                         timeout=10)
        for p in r.json().get("photos", []):
            img = requests.get(p["src"]["large2x"], timeout=10).content
            out = accept(f"pexels_{p['id']}", img)
            if out: return out
    except: pass

    try:
        r = requests.get("https://pixabay.com/api/",
                         params={"key": PIXABAY_KEY, "q": query,
                                 "orientation": "vertical", "per_page": 15},
                         timeout=10)
        for h in r.json().get("hits", []):
            img = requests.get(h["largeImageURL"], timeout=10).content
            out = accept(f"pixabay_{h['id']}", img)
            if out: return out
    except: pass

    return Image.new("RGB", VIDEO_SIZE, (10,10,10)).tobytes()

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    clean = normalize(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(clean, "en-US-GuyNeural", rate="+16%", pitch="-4Hz")
    await tts.save(out)

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    used_topics = load_json(TOPIC_TEXT_FILE, [])
    used_embeddings = load_json(TOPIC_EMB_FILE, [])

    category_key = random.choice(list(TOPICS.keys()))
    category = TOPICS[category_key]

    topic = None
    topic_emb = None

    for _ in range(10):
        candidate = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=(
                f"Give ONE real, non-famous, factual topic about {category['desc']}. "
                f"Avoid repeating or rewording these: {used_topics[-10:]}. "
                f"No Antikythera."
            )
        ).text.strip()

        norm = normalize(candidate)
        if any(b in norm for b in BANNED_TOPICS):
            continue

        emb = embed_text(client, candidate)
        if is_semantic_repeat(emb, used_embeddings):
            continue

        topic = candidate
        topic_emb = emb
        break

    if not topic:
        raise RuntimeError("❌ Could not generate unique topic")

    used_topics.append(normalize(topic))
    used_embeddings.append(topic_emb)
    save_json(TOPIC_TEXT_FILE, used_topics, MAX_TOPIC_MEMORY)
    save_json(TOPIC_EMB_FILE, used_embeddings, MAX_TOPIC_MEMORY)

    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"""
You are a professional documentary filmmaker.
Narration = spoken words only.
Keywords = visual search terms only.

Topic: {topic}
Category: {category['desc']}
""",
        config={"response_mime_type":"application/json","response_schema":GENAI_SCHEMA}
    )

    data = json.loads(res.text)
    clips = []

    for i, scene in enumerate(data["scenes"]):
        audio_p = os.path.join(BASE_DIR, f"scene_{i}.mp3")
        await generate_voice(scene["narration"], audio_p)
        audio = AudioFileClip(audio_p)

        img_bytes = fetch_image(category["bias"] + " " + " ".join(scene["keywords"]))
        img_path = os.path.join(BASE_DIR, "frame.png")
        Image.open(io.BytesIO(img_bytes)).resize(VIDEO_SIZE).save(img_path)

        base = ImageClip(img_path).set_duration(audio.duration)
        clips.append(CompositeVideoClip([base]).set_audio(audio))

    video = concatenate_videoclips(clips).subclip(0, MAX_DURATION)

    out = os.path.join(BASE_DIR, "shorts_final.mp4")
    video.write_videofile(out, fps=FPS, bitrate=BITRATE,
                          codec="libx264", audio_codec="aac")

    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    yt = build("youtube", "v3", credentials=creds)

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": "🧠 " + data["title"],
                "description": data["description"] + "\n\n#shorts #science #education",
                "categoryId": "28"
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    print(f"🚀 Uploaded UNIQUE semantic short | {category_key} | {topic}")

if __name__ == "__main__":
    asyncio.run(run())
