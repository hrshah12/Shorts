import os, json, asyncio, random, requests, numpy as np, re, hashlib, math, io, datetime
import base64, pickle
from google import genai
from PIL import Image
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips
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
TOPIC_TEXT_FILE = "used_topics.json"
TOPIC_EMB_FILE = "used_topic_embeddings.json"
IMAGE_CACHE_FILE = "used_images.json"
VIDEO_STATS_FILE = "video_performance.json"
CATEGORY_SCORE_FILE = "category_scores.json"

SIMILARITY_THRESHOLD = 0.82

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
        json.dump(data, f, indent=2)

def normalize(text):
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", "", text)
    return re.sub(r"\s+", " ", text).strip()

def cosine(a, b):
    dot = sum(x*y for x,y in zip(a,b))
    na = math.sqrt(sum(x*x for x in a))
    nb = math.sqrt(sum(x*x for x in b))
    return dot / (na*nb)

# ======================================================
# GEMINI EMBEDDINGS
# ======================================================
def embed_text(client, text):
    res = client.models.embed_content(
        model="models/embedding-001",
        contents=text
    )
    return res["embedding"]

def is_semantic_repeat(new_emb, old_embs):
    return any(cosine(new_emb, e) >= SIMILARITY_THRESHOLD for e in old_embs)

# ======================================================
# CATEGORIES (WAR ADDED)
# ======================================================
BASE_CATEGORIES = {
    "deep_ocean": "deep ocean abyssal pressure bioluminescence survival",
    "human_body": "human body biology microscopic organs",
    "engineering": "human engineering machines infrastructure",
    "history": "ancient history lost technology civilization",
    "war_history": (
        "historical wars battles military strategy causes consequences "
        "India world history neutral educational"
    )
}

def choose_category():
    scores = load_json(CATEGORY_SCORE_FILE, {})
    weighted = []

    for k in BASE_CATEGORIES:
        weight = scores.get(k, 1.0)
        weighted.extend([k] * max(1, int(weight)))

    return random.choice(weighted)

# ======================================================
# IMAGE FETCH (ZERO REPEAT)
# ======================================================
def fetch_image(query):
    used = set(load_json(IMAGE_CACHE_FILE, []))

    def accept(img_id, content):
        h = hashlib.md5(content).hexdigest()
        if img_id in used or h in used:
            return None
        used.update([img_id, h])
        save_json(IMAGE_CACHE_FILE, list(used))
        return content

    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 15, "orientation": "portrait"},
            timeout=10
        )
        for p in r.json().get("photos", []):
            img = requests.get(p["src"]["large2x"], timeout=10).content
            out = accept(f"pexels_{p['id']}", img)
            if out:
                return out
    except:
        pass

    return Image.new("RGB", VIDEO_SIZE, (10,10,10)).tobytes()

# ======================================================
# VOICE
# ======================================================
async def generate_voice(text, out):
    tts = edge_tts.Communicate(
        normalize(text).replace(". ", ".\n"),
        "en-US-GuyNeural",
        rate="+16%",
        pitch="-4Hz"
    )
    await tts.save(out)

# ======================================================
# ANALYTICS FEEDBACK LOOP
# ======================================================
def update_analytics(video_id, category, youtube_analytics):
    today = datetime.date.today().isoformat()
    response = youtube_analytics.reports().query(
        ids="channel==MINE",
        startDate="2023-01-01",
        endDate=today,
        metrics="views,estimatedMinutesWatched,averageViewDuration,likes,subscribersGained",
        filters=f"video=={video_id}"
    ).execute()

    if not response.get("rows"):
        return

    views, minutes, avg_dur, likes, subs = response["rows"][0]

    score = (
        views * 1.0 +
        avg_dur * 2.0 +
        likes * 3.0 +
        subs * 5.0
    )

    perf = load_json(VIDEO_STATS_FILE, {})
    perf[video_id] = {"category": category, "score": score}
    save_json(VIDEO_STATS_FILE, perf)

    cat_scores = load_json(CATEGORY_SCORE_FILE, {})
    cat_scores[category] = cat_scores.get(category, 1.0) * 0.9 + score * 0.001
    save_json(CATEGORY_SCORE_FILE, cat_scores)

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    used_topics = load_json(TOPIC_TEXT_FILE, [])
    used_embs = load_json(TOPIC_EMB_FILE, [])

    category = choose_category()
    topic = None
    emb = None

    for _ in range(10):
        candidate = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=(
                f"Give ONE real historical topic about {BASE_CATEGORIES[category]}. "
                f"Neutral, factual, educational. No gore."
            )
        ).text.strip()

        norm = normalize(candidate)
        e = embed_text(client, candidate)

        if norm not in used_topics and not is_semantic_repeat(e, used_embs):
            topic, emb = candidate, e
            break

    if not topic:
        raise RuntimeError("❌ Topic pool exhausted")

    used_topics.append(normalize(topic))
    used_embs.append(emb)
    save_json(TOPIC_TEXT_FILE, used_topics[-300:])
    save_json(TOPIC_EMB_FILE, used_embs[-300:])

    audio_p = "voice.mp3"
    await generate_voice(topic, audio_p)
    audio = AudioFileClip(audio_p)

    img_bytes = fetch_image(topic + " historical")
    img_path = "frame.jpg"
    Image.open(io.BytesIO(img_bytes)).resize(VIDEO_SIZE).save(img_path)

    clip = ImageClip(img_path).set_duration(audio.duration).set_audio(audio)
    video = concatenate_videoclips([clip]).subclip(0, MAX_DURATION)

    out = "shorts_final.mp4"
    video.write_videofile(out, fps=FPS, bitrate=BITRATE,
                          codec="libx264", audio_codec="aac")

    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    yt = build("youtube", "v3", credentials=creds)
    yt_analytics = build("youtubeAnalytics", "v2", credentials=creds)

    upload = yt.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": "📜 " + topic,
                "description": "#shorts #history #war #education",
                "categoryId": "28"
            },
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    update_analytics(upload["id"], category, yt_analytics)

    print(f"🚀 Uploaded | {category} | {topic}")

if __name__ == "__main__":
    asyncio.run(run())
