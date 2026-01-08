import os, json, asyncio, random, requests, numpy as np, re, base64
from google import genai
from PIL import Image, ImageDraw, ImageFont
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip,
    CompositeAudioClip, concatenate_audioclips, vfx
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
import edge_tts
import pyttsx3

# ======================================================
# GLOBAL SETTINGS
# ======================================================
VIDEO_SIZE = (1080, 1920)
FPS = 30
BITRATE = "10M"
MAX_DURATION = 58.0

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

# ======================================================
# FILES
# ======================================================
USED_TOPICS_FILE = "used_topics.json"
USED_IMAGES_FILE = "used_images.json"

# ======================================================
# UTIL
# ======================================================
def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        return json.load(open(path))
    except:
        return default

def save_json(path, data):
    json.dump(data, open(path, "w"), indent=2)

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    return re.sub(r"\s+", " ", t).strip()

def loop_audio(audio, duration):
    if audio.duration >= duration:
        return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, duration)

# ======================================================
# IMAGE FETCH (NO FALLBACK, HARD FAIL)
# ======================================================
def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))

    for api in ["pexels", "pixabay"]:
        try:
            if api == "pexels":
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
            else:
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

    raise RuntimeError(f"❌ No image found for: {query}")

# ======================================================
# IMAGE PROCESSING (9:16 CENTER CROP)
# ======================================================
def process_image(raw, out):
    open("temp.png", "wb").write(raw)
    img = Image.open("temp.png").convert("RGB")
    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    if w / h > target:
        nw = int(h * target)
        img = img.crop(((w - nw) // 2, 0, (w + nw) // 2, h))
    else:
        nh = int(w / target)
        img = img.crop((0, (h - nh) // 2, w, (h + nh) // 2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img.save(out)
    return out

# ======================================================
# VOICE (EDGE → FALLBACK)
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")

    # --- Try Edge TTS ---
    try:
        tts = edge_tts.Communicate(
            clean,
            voice="en-US-GuyNeural",
            rate="+16%",
            pitch="-4Hz"
        )
        await tts.save(out)
        return
    except Exception as e:
        print("⚠️ Edge TTS failed, falling back:", e)

    # --- Fallback: pyttsx3 ---
    engine = pyttsx3.init()
    engine.setProperty("rate", 165)
    engine.save_to_file(clean, out)
    engine.runAndWait()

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
# SCRIPT
# ======================================================
def get_script(client, topic):
    prompt = f"""
Return ONLY valid JSON.
{{"title":"","description":"","scenes":[{{"narration":"","keywords":[]}}]}}

Rules:
- Documentary style
- No numbering
- No lists

Topic: {topic}
Minimum 5 scenes.
"""
    for _ in range(4):
        raw = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt
        ).text
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                data = json.loads(m.group())
                if len(data.get("scenes", [])) >= 5:
                    return data
            except:
                pass

    raise RuntimeError("❌ Script generation failed")

# ======================================================
# MAIN
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    used_topics = load_json(USED_TOPICS_FILE, [])

    topic = None
    for _ in range(6):
        candidate = client.models.generate_content(
            model="gemini-2.0-flash",
            contents="Give one real historical war or major world event."
        ).text.strip()
        if candidate.lower() not in used_topics:
            topic = candidate
            break

    if not topic:
        raise RuntimeError("❌ Topic exhausted")

    data = get_script(client, topic)
    clips = []

    for i, s in enumerate(data["scenes"]):
        audio_p = f"scene_{i}.mp3"
        img_p = f"scene_{i}.png"

        await generate_voice(s["narration"], audio_p)
        audio = AudioFileClip(audio_p)

        raw = fetch_image(" ".join(s["keywords"]))
        process_image(raw, img_p)

        base = ImageClip(img_p).set_duration(audio.duration)
        subs = subtitle_clip(s["narration"], audio.duration)
        clips.append(CompositeVideoClip([base, subs]).set_audio(audio))

    video = concatenate_videoclips(clips, method="compose")
    video = video.subclip(0, min(video.duration, MAX_DURATION))

    layers = [video.audio]
    if os.path.exists("background.mp3"):
        layers.append(loop_audio(AudioFileClip("background.mp3").volumex(0.08), video.duration))
    if os.path.exists("dark_drone.mp3"):
        layers.append(loop_audio(AudioFileClip("dark_drone.mp3").volumex(0.12), video.duration))

    video = video.set_audio(CompositeAudioClip(layers))
    out = "shorts_final.mp4"
    video.write_videofile(out, fps=FPS, bitrate=BITRATE,
                          codec="libx264", audio_codec="aac")

    token = json.loads(TOKEN_JSON) if TOKEN_JSON.strip().startswith("{") else \
            json.loads(base64.b64decode(TOKEN_JSON))
    creds = Credentials.from_authorized_user_info(token)
    yt = build("youtube", "v3", credentials=creds)

    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": "🧠 " + data["title"],
                "description": data["description"] + "\n\n#shorts #history #documentary",
                "categoryId": "28"
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        },
        media_body=MediaFileUpload(out, resumable=True)
    ).execute()

    used_topics.append(topic.lower())
    save_json(USED_TOPICS_FILE, used_topics[-100:])
    print("🚀 SHORT UPLOADED SUCCESSFULLY")

if __name__ == "__main__":
    asyncio.run(run())
