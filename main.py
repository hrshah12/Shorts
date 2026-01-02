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
# MEMORY FILES
# ======================================================
USED_TOPICS_FILE = os.path.join(BASE_DIR, "used_topics.json")
USED_IMAGES_FILE = os.path.join(BASE_DIR, "used_images.json")
COOLDOWN_FILE = os.path.join(BASE_DIR, "category_cooldowns.json")

BANNED_TOPICS = {"antikythera", "antikythera mechanism"}

# ======================================================
# MEMORY HELPERS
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
# NORMALIZATION (CRITICAL)
# ======================================================
def normalize_topic(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", "", text)
    text = re.sub(r"\b(the|how|why|what|does|did|is|are)\b", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()

# ======================================================
# CATEGORY COOLDOWNS
# ======================================================
CATEGORY_COOLDOWNS = {
    "history": 3,
    "engineering": 2,
    "human_body": 2,
    "deep_ocean": 2
}

def pick_category():
    cooldowns = load_json(COOLDOWN_FILE, {k:0 for k in CATEGORY_COOLDOWNS})
    available = [k for k,v in cooldowns.items() if v == 0]
    if not available:
        available = list(cooldowns.keys())

    chosen = random.choice(available)

    for k in cooldowns:
        cooldowns[k] = max(0, cooldowns[k] - 1)
    cooldowns[chosen] = CATEGORY_COOLDOWNS[chosen]

    save_json(COOLDOWN_FILE, cooldowns)
    return chosen

# ======================================================
# CATEGORIES
# ======================================================
TOPICS = {
    "deep_ocean": {
        "desc": "deep ocean pressure abyssal zone bioluminescence survival",
        "bias": "cinematic underwater deep sea submarine abyssal"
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
        "bias": "archaeology excavation tools ruins artifact macro"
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
# TEXT CLEANING
# ======================================================
def clean_text(text):
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\[[^\]]+\]", "", text)
    text = re.sub(r"\(.*?\)", "", text)
    return re.sub(r"\s+", " ", text).strip()

# ======================================================
# FALLBACK IMAGE
# ======================================================
def get_fallback():
    p = os.path.join(BASE_DIR, "fallback.jpg")
    if not os.path.exists(p):
        Image.new("RGB", VIDEO_SIZE, (10,10,10)).save(p)
    return p

FALLBACK_IMAGE = get_fallback()

# ======================================================
# IMAGE FETCH WITH HARD DEDUP
# ======================================================
def fetch_image(query):
    used_images = set(load_json(USED_IMAGES_FILE, []))

    # ---------- PEXELS ----------
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 10, "orientation": "portrait"},
            timeout=10
        )
        if r.status_code == 200:
            photos = r.json().get("photos", [])
            random.shuffle(photos)
            for p in photos:
                img_id = f"pexels_{p['id']}"
                if img_id not in used_images:
                    used_images.add(img_id)
                    save_json(USED_IMAGES_FILE, list(used_images))
                    return requests.get(p["src"]["large2x"], timeout=10).content
    except:
        pass

    # ---------- PIXABAY ----------
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={"key": PIXABAY_KEY,"q": query,"image_type":"photo","orientation":"vertical","per_page":10},
            timeout=10
        )
        if r.status_code == 200:
            hits = r.json().get("hits", [])
            random.shuffle(hits)
            for h in hits:
                img_id = f"pixabay_{h['id']}"
                if img_id not in used_images:
                    used_images.add(img_id)
                    save_json(USED_IMAGES_FILE, list(used_images))
                    return requests.get(h["largeImageURL"], timeout=10).content
    except:
        pass

    return open(FALLBACK_IMAGE, "rb").read()

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(clean, voice="en-US-GuyNeural", rate="+16%", pitch="-4Hz")
    await tts.save(out)

# ======================================================
# AUDIO LOOP
# ======================================================
def loop_audio(audio, duration):
    if audio.duration >= duration:
        return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio]*loops).subclip(0, duration)

# ======================================================
# IMAGE PROCESSING
# ======================================================
def cinematic_image(raw):
    raw_p = os.path.join(BASE_DIR,"raw.png")
    out_p = os.path.join(BASE_DIR,"processed.png")
    open(raw_p,"wb").write(raw)

    img = Image.open(raw_p).convert("RGB")
    w,h = img.size
    target = VIDEO_SIZE[0]/VIDEO_SIZE[1]

    if w/h > target:
        nw = int(h*target)
        img = img.crop(((w-nw)//2,0,(w+nw)//2,h))
    else:
        nh = int(w/target)
        img = img.crop((0,(h-nh)//2,w,(h+nh)//2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.4)
    img = ImageEnhance.Color(img).enhance(0.7)

    mask = Image.new("L", VIDEO_SIZE, 255)
    d = ImageDraw.Draw(mask)
    d.ellipse([-500,-700,1580,2620], fill=0)
    mask = mask.filter(ImageFilter.GaussianBlur(280))
    img.paste((0,0,0),(0,0),mask)

    img.save(out_p)
    return out_p

# ======================================================
# SUBTITLES
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()
    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0))
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",90)
        idx = min(int(t/duration*len(words)), len(words)-1)
        word = words[idx].upper()
        box = d.textbbox((0,0),word,font=font)
        x = (VIDEO_SIZE[0]-(box[2]-box[0]))//2
        y = VIDEO_SIZE[1]//2
        d.text((x+5,y+5),word,font=font,fill=(20,20,20))
        d.text((x,y),word,font=font,fill=(255,255,255))
        return np.array(img)

    return VideoClip(make_frame,duration=duration).fx(vfx.mask_color,color=[0,0,0],thr=10)

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    used_topics = load_json(USED_TOPICS_FILE, [])

    category_key = pick_category()
    category = TOPICS[category_key]

    topic = None
    used_norm = [normalize_topic(t) for t in used_topics]

    for _ in range(6):
        candidate = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=(
                f"Give ONE real factual topic about {category['desc']}. "
                f"Do NOT repeat these or close variants: {', '.join(used_topics[-5:])}. "
                f"Do NOT mention Antikythera."
            )
        ).text.strip()

        norm = normalize_topic(candidate)
        if norm not in used_norm and not any(b in norm for b in BANNED_TOPICS):
            topic = candidate
            break

    if not topic:
        raise RuntimeError("❌ Topic generation failed")

    prompt = f"""
You are a professional documentary filmmaker.
Educational only. Real facts only.
Narration = spoken words.
Keywords = visual search terms.

Topic: {topic}
Category: {category['desc']}
"""

    data = json.loads(
        client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt,
            config={"response_mime_type":"application/json","response_schema":GENAI_SCHEMA}
        ).text
    )

    clips=[]
    for i,scene in enumerate(data["scenes"]):
        audio_p = os.path.join(BASE_DIR,f"scene_{i}.mp3")
        await generate_voice(scene["narration"],audio_p)
        audio = AudioFileClip(audio_p)

        img = cinematic_image(fetch_image(category["bias"]+" "+" ".join(scene["keywords"])))
        z1,z2 = random.uniform(1.05,1.08),random.uniform(1.18,1.25)
        base = ImageClip(img).set_duration(audio.duration).resize(lambda t:z1+(z2-z1)*(t/audio.duration))
        subs = subtitle_clip(scene["narration"],audio.duration)

        clips.append(CompositeVideoClip([base,subs]).set_audio(audio))

    video = concatenate_videoclips(clips,method="compose")
    if video.duration>MAX_DURATION:
        video = video.subclip(0,MAX_DURATION)

    layers=[video.audio]
    for bg,vol in [("background.mp3",0.08),("dark_drone.mp3",0.15)]:
        p=os.path.join(BASE_DIR,bg)
        if os.path.exists(p):
            layers.append(loop_audio(AudioFileClip(p).volumex(vol),video.duration))

    video = video.set_audio(CompositeAudioClip(layers))

    out=os.path.join(BASE_DIR,"shorts_final.mp4")
    video.write_videofile(out,fps=FPS,bitrate=BITRATE,codec="libx264",audio_codec="aac")

    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    yt = build("youtube","v3",credentials=creds)

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet":{
                "title":"🧠 "+data["title"],
                "description":data["description"]+"\n\n#shorts #science #education",
                "categoryId":"28"
            },
            "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}
        },
        media_body=MediaFileUpload(out,resumable=True)
    ).execute()

    used_topics.append(normalize_topic(topic))
    save_json(USED_TOPICS_FILE, used_topics)

    print(f"🚀 Uploaded | Category: {category_key} | Topic: {topic}")

if __name__=="__main__":
    asyncio.run(run())
