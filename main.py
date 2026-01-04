import os, json, asyncio, random, requests, numpy as np, re, base64
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip,
    CompositeAudioClip, concatenate_audioclips, vfx
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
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
    raise RuntimeError("❌ Missing env vars")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

# ======================================================
# FILES
# ======================================================
USED_TOPICS_FILE = "used_topics.json"
USED_IMAGES_FILE = "used_images.json"
SERIES_FILE = "series_manager.json"
FALLBACK_IMAGE = "fallback.jpg"

# ======================================================
# UTIL
# ======================================================
def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r") as f:
        return json.load(f)

def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)

def normalize(text):
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", "", text)
    text = re.sub(r"\b(the|how|why|what|is|are|was|were)\b", "", text)
    return re.sub(r"\s+", " ", text).strip()

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    return re.sub(r"\s+", " ", t).strip()

# ======================================================
# TOPIC MEMORY
# ======================================================
def topic_is_new(candidate, used):
    norm = normalize(candidate)
    return norm not in used

# ======================================================
# SERIES MANAGER
# ======================================================
def get_series_topic(client):
    state = load_json(SERIES_FILE, {
        "active": False, "topic": "", "part": 0, "max_parts": 0
    })

    if state["active"] and state["part"] < state["max_parts"]:
        state["part"] += 1
        save_json(SERIES_FILE, state)
        return f"{state['topic']} – Part {state['part']}"

    topic = client.models.generate_content(
        model="gemini-2.0-flash",
        contents="Give one real historical war or major event suitable for a documentary series."
    ).text.strip()

    state = {
        "active": True,
        "topic": topic,
        "part": 1,
        "max_parts": random.randint(2, 3)
    }
    save_json(SERIES_FILE, state)
    return f"{topic} – Part 1"

# ======================================================
# IMAGE FETCH (ZERO REPEAT)
# ======================================================
def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))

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
    except:
        pass

    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={"key": PIXABAY_KEY, "q": query, "orientation": "vertical", "per_page": 15},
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

    return open(FALLBACK_IMAGE, "rb").read()

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(
        clean, voice="en-US-GuyNeural", rate="+16%", pitch="-4Hz"
    )
    await tts.save(out)

# ======================================================
# SCRIPT (GUARDED)
# ======================================================
def get_script(client, topic):
    prompt = f"""
Return ONLY valid JSON.
No lists. No numbering. No meta text.

{{"title":"","description":"","scenes":[{{"narration":"","keywords":[]}}]}}

Topic: {topic}
"""

    for _ in range(4):
        raw = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt
        ).text

        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            continue

        try:
            data = json.loads(match.group())
            if isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 5:
                return data
        except:
            pass

    return {
        "title": topic,
        "description": f"A documentary short about {topic}.",
        "scenes": [
            {"narration": f"{topic} changed the course of history.", "keywords": [topic]},
            {"narration": "Its consequences still shape the world today.", "keywords": ["impact"]}
        ]
    }

# ======================================================
# SUBTITLES
# ======================================================
def subtitle_clip(text, duration):
    words = clean_text(text).split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0))
        d = ImageDraw.Draw(img)
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 85
        )
        idx = min(int(t/duration*len(words)), len(words)-1)
        word = words[idx].upper()
        w = d.textbbox((0,0), word, font=font)[2]
        x = (VIDEO_SIZE[0]-w)//2
        y = int(VIDEO_SIZE[1]*0.65)
        d.text((x+4,y+4), word, font=font, fill=(0,0,0))
        d.text((x,y), word, font=font, fill=(255,255,255))
        return np.array(img)

    return VideoClip(make_frame, duration=duration).fx(
        vfx.mask_color, color=[0,0,0], thr=10
    )

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    used_topics = load_json(USED_TOPICS_FILE, [])

    topic = None
    for _ in range(5):
        candidate = get_series_topic(client)
        if topic_is_new(candidate, used_topics):
            topic = candidate
            break

    if not topic:
        raise RuntimeError("❌ Topic exhausted")

    data = get_script(client, topic)

    clips = []
    for i, scene in enumerate(data["scenes"]):
        audio_p = f"scene_{i}.mp3"
        await generate_voice(scene["narration"], audio_p)
        audio = AudioFileClip(audio_p)

        img = fetch_image(" ".join(scene["keywords"]))
        Image.open("fallback.jpg").save("fallback.jpg")  # ensure exists
        open("raw.png","wb").write(img)
        img_path = "raw.png"

        base = ImageClip(img_path).set_duration(audio.duration)
        subs = subtitle_clip(scene["narration"], audio.duration)
        clips.append(CompositeVideoClip([base, subs]).set_audio(audio))

    video = concatenate_videoclips(clips, method="compose")
    video = video.subclip(0, min(video.duration, MAX_DURATION))

    layers = [video.audio]
    if os.path.exists("background.mp3"):
        layers.append(loop_audio(AudioFileClip("background.mp3").volumex(0.07), video.duration))
    if os.path.exists("dark_drone.mp3"):
        layers.append(loop_audio(AudioFileClip("dark_drone.mp3").volumex(0.12), video.duration))

    video = video.set_audio(CompositeAudioClip(layers))
    out = "shorts_final.mp4"
    video.write_videofile(out, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    token = json.loads(TOKEN_JSON) if TOKEN_JSON.strip().startswith("{") else json.loads(base64.b64decode(TOKEN_JSON))
    creds = Credentials.from_authorized_user_info(token)
    yt = build("youtube", "v3", credentials=creds)

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet":{
                "title":"🧠 "+data["title"],
                "description":data["description"]+"\n\n#shorts #history #documentary",
                "categoryId":"28"
            },
            "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    used_topics.append(normalize(topic))
    save_json(USED_TOPICS_FILE, used_topics[-50:])

    print(f"🚀 Uploaded: {topic}")

if __name__ == "__main__":
    asyncio.run(run())
