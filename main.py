import os, json, asyncio, random, requests, numpy as np, re, math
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

client = genai.Client(api_key=GEMINI_KEY)
PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

# ======================================================
# MEMORY FILES
# ======================================================
USED_TOPICS_FILE = "used_topics.json"
USED_EMBED_FILE = "used_embeddings.json"
USED_IMAGES_FILE = "used_images.json"
COOLDOWN_FILE = "category_cooldowns.json"

# ======================================================
# BANS
# ======================================================
BANNED_TERMS = {"antikythera", "antikythera mechanism"}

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

# ======================================================
# SEMANTIC EMBEDDINGS
# ======================================================
def embed_text(text: str):
    res = client.models.embed_content(
        model="models/embedding-001",
        contents=text
    )
    return res.embeddings[0].values

def cosine_similarity(a, b):
    dot = sum(x*y for x,y in zip(a,b))
    mag_a = math.sqrt(sum(x*x for x in a))
    mag_b = math.sqrt(sum(x*x for x in b))
    return dot / (mag_a * mag_b + 1e-8)

def is_semantic_duplicate(text, threshold=0.88):
    embeds = load_json(USED_EMBED_FILE, [])
    vec = embed_text(text)

    for e in embeds:
        if cosine_similarity(vec, e) > threshold:
            return True

    embeds.append(vec)
    save_json(USED_EMBED_FILE, embeds[-100:])
    return False

# ======================================================
# CATEGORY ROTATION
# ======================================================
CATEGORY_COOLDOWNS = {
    "history": 3,
    "engineering": 2,
    "human_body": 2,
    "deep_ocean": 2,
    "war": 3
}

TOPICS = {
    "deep_ocean": {
        "desc": "deep ocean pressure abyssal zone bioluminescence",
        "bias": "cinematic underwater deep sea submarine abyssal"
    },
    "human_body": {
        "desc": "human body biology organs nervous system",
        "bias": "microscopic medical macro human anatomy cells"
    },
    "engineering": {
        "desc": "complex human engineering infrastructure machines",
        "bias": "cinematic engineering macro industrial machinery"
    },
    "history": {
        "desc": "ancient history lost technology civilizations",
        "bias": "archaeology excavation ruins artifact macro"
    },
    "war": {
        "desc": "historical wars causes battles consequences",
        "bias": "historical battlefield archive documentary"
    }
}

def pick_category():
    cd = load_json(COOLDOWN_FILE, {k:0 for k in CATEGORY_COOLDOWNS})
    available = [k for k,v in cd.items() if v == 0] or list(cd.keys())
    chosen = random.choice(available)

    for k in cd:
        cd[k] = max(0, cd[k]-1)
    cd[chosen] = CATEGORY_COOLDOWNS[chosen]

    save_json(COOLDOWN_FILE, cd)
    return chosen

# ======================================================
# TEXT CLEANING
# ======================================================
def clean_text(text):
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[[^\]]+\]", "", text)
    text = re.sub(r"\(.*?\)", "", text)
    return re.sub(r"\s+", " ", text).strip()

# ======================================================
# IMAGE FETCH (HARD DEDUP)
# ======================================================
def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))

    # PEXELS
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 15, "orientation": "portrait"},
            timeout=10
        )
        for p in r.json().get("photos", []):
            pid = f"pexels_{p['id']}"
            if pid not in used:
                used.add(pid)
                save_json(USED_IMAGES_FILE, list(used))
                return requests.get(p["src"]["large2x"]).content
    except: pass

    # PIXABAY
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={"key": PIXABAY_KEY,"q": query,"per_page":15,"orientation":"vertical"},
            timeout=10
        )
        for h in r.json().get("hits", []):
            pid = f"pixabay_{h['id']}"
            if pid not in used:
                used.add(pid)
                save_json(USED_IMAGES_FILE, list(used))
                return requests.get(h["largeImageURL"]).content
    except: pass

    return Image.new("RGB", VIDEO_SIZE, (10,10,10)).tobytes()

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(clean, "en-US-GuyNeural", rate="+16%", pitch="-4Hz")
    await tts.save(out)

# ======================================================
# VIDEO HELPERS
# ======================================================
def cinematic_image(raw):
    p = os.path.join(BASE_DIR, "img.png")
    open(p,"wb").write(raw)
    img = Image.open(p).convert("RGB").resize(VIDEO_SIZE)
    img.save(p)
    return p

def subtitle_clip(text, duration):
    words = clean_text(text).split()
    def frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0))
        d = ImageDraw.Draw(img)
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",90)
        i = min(int(t/duration*len(words)), len(words)-1)
        w = words[i].upper()
        box = d.textbbox((0,0),w,font=f)
        x = (VIDEO_SIZE[0]-(box[2]-box[0]))//2
        y = VIDEO_SIZE[1]//2
        d.text((x+5,y+5),w,font=f,fill=(20,20,20))
        d.text((x,y),w,font=f,fill=(255,255,255))
        return np.array(img)
    return VideoClip(frame,duration=duration).fx(vfx.mask_color,[0,0,0])

# ======================================================
# MAIN
# ======================================================
async def run():
    category_key = pick_category()
    cat = TOPICS[category_key]

    # -------- Topic generation with semantic guard --------
    topic = None
    for _ in range(10):
        t = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=f"Give ONE real factual topic about {cat['desc']}."
        ).text.strip().lower()

        if any(b in t for b in BANNED_TERMS):
            continue
        if not is_semantic_duplicate(t):
            topic = t
            break

    if not topic:
        raise RuntimeError("Topic exhausted")

    # -------- Script --------
    prompt = f"""
Educational documentary.
No fiction. No horror.
Narration only.

Topic: {topic}
"""
    data = json.loads(
        client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
            config={"response_mime_type":"application/json"}
        ).text
    )

    clips=[]
    for i,s in enumerate(data["scenes"]):
        a = f"scene_{i}.mp3"
        await generate_voice(s["narration"], a)
        audio = AudioFileClip(a)

        img = cinematic_image(fetch_image(cat["bias"]+" "+" ".join(s["keywords"])))
        base = ImageClip(img).set_duration(audio.duration)
        subs = subtitle_clip(s["narration"], audio.duration)

        clips.append(CompositeVideoClip([base,subs]).set_audio(audio))

    video = concatenate_videoclips(clips)
    video = video.subclip(0, min(video.duration, MAX_DURATION))
    out = "shorts_final.mp4"

    video.write_videofile(out, fps=FPS, bitrate=BITRATE)

    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    yt = build("youtube","v3",credentials=creds)

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet":{
                "title":"🧠 "+data["title"],
                "description":data["description"]+"\n#shorts #education #science",
                "categoryId":"28"
            },
            "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}
        },
        media_body=MediaFileUpload(out,resumable=True)
    ).execute()

    print("🚀 UPLOADED:", topic)

if __name__ == "__main__":
    asyncio.run(run())
