import os, json, asyncio, random, requests, numpy as np, re, base64, time
from google import genai
from google.genai import errors # Critical for catching quota errors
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

from series_manager import SeriesManager
from analytics import Analytics

# ======================================================
# SETTINGS
# ======================================================
VIDEO_SIZE = (1080, 1920)
FPS = 30
BITRATE = "10M"
MAX_DURATION = 58.0

GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

if not GEMINI_KEY or not TOKEN_JSON:
    raise RuntimeError("❌ Missing GEMINI_KEY or TOKEN_JSON")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}
USED_TOPICS_FILE = "used_topics.json"
USED_IMAGES_FILE = "used_images.json"

# ======================================================
# NEW: QUOTA HANDLING (RETRY LOGIC)
# ======================================================
def safe_generate(client, prompt, model_name="gemini-1.5-flash"):
    """Retries generation if quota is exceeded (Error 429)."""
    for attempt in range(5):
        try:
            return client.models.generate_content(model=model_name, contents=prompt)
        except errors.ClientError as e:
            if "429" in str(e):
                wait = (2 ** attempt) + random.random()
                print(f"⚠️ Quota hit (429). Retrying in {wait:.1f}s...")
                time.sleep(wait)
            else:
                raise e
    raise RuntimeError("❌ Quota exhausted after multiple retries.")

# ======================================================
# UTILS & ASSETS
# ======================================================
def load_json(path, default):
    if not os.path.exists(path): return default
    try: return json.load(open(path))
    except: return default

def save_json(path, data):
    json.dump(data, open(path, "w"), indent=2)

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    return re.sub(r"\s+", " ", t).strip()

def loop_audio(audio, duration):
    if audio.duration >= duration: return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, duration)

def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))
    for api in ["pexels", "pixabay"]:
        try:
            if api == "pexels":
                r = requests.get("https://api.pexels.com/v1/search", headers=PEXELS_HEADERS,
                                 params={"query": query, "per_page": 15, "orientation": "portrait"}, timeout=10)
                for p in r.json().get("photos", []):
                    pid = f"pexels_{p['id']}"
                    if pid not in used:
                        used.add(pid); save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(p["src"]["large2x"]).content
            else:
                r = requests.get("https://pixabay.com/api/", 
                                 params={"key": PIXABAY_KEY, "q": query, "orientation": "vertical", "per_page": 15}, timeout=10)
                for h in r.json().get("hits", []):
                    pid = f"pixabay_{h['id']}"
                    if pid not in used:
                        used.add(pid); save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(h["largeImageURL"]).content
        except: pass
    raise RuntimeError(f"❌ No image found for: {query}")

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
    img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save(out)
    return out

async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")
    try:
        tts = edge_tts.Communicate(clean, voice="en-US-ChristopherNeural", rate="+16%")
        await tts.save(out)
    except:
        engine = pyttsx3.init()
        engine.save_to_file(clean, out)
        engine.runAndWait()

def subtitle_clip(text, duration):
    words = clean_text(text).split()
    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        d = ImageDraw.Draw(img)
        font_p = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        try: font = ImageFont.truetype(font_p, 85)
        except: font = ImageFont.load_default()
        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        w = d.textbbox((0, 0), word, font=font)[2]
        x, y = (VIDEO_SIZE[0] - w) // 2, int(VIDEO_SIZE[1] * 0.65)
        d.text((x + 4, y + 4), word, font=font, fill=(0, 0, 0))
        d.text((x, y), word, font=font, fill=(255, 255, 255))
        return np.array(img)
    return VideoClip(make_frame, duration=duration).fx(vfx.mask_color, color=[0, 0, 0], thr=10)

# ======================================================
# MAIN RUNNER
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    sm, an = SeriesManager(), Analytics()
    used_topics = load_json(USED_TOPICS_FILE, [])

    # Topic Selection (Using safe_generate)
    topic = None
    series_name, part = sm.get_active_info()
    context_str = f"Part {part} of series '{series_name}'" if series_name else "Standalone"

    for _ in range(6):
        resp = safe_generate(client, f"Give one real historical war or major world event name. Avoid: {used_topics[-20:]}")
        candidate = resp.text.strip()
        if candidate.lower() not in used_topics:
            topic = candidate; break
    if not topic: raise RuntimeError("❌ Topic exhausted")

    # Script Generation (Using safe_generate)
    prompt = f"Return ONLY valid JSON.\n{{\"title\":\"\",\"description\":\"\",\"scenes\":[{{\"narration\":\"\",\"keywords\":[]}}]}}\nRules: Documentary style. Topic: {topic}."
    data = None
    for _ in range(4):
        resp = safe_generate(client, prompt)
        m = re.search(r"\{.*\}", resp.text, re.S)
        if m:
            try:
                data = json.loads(m.group())
                if len(data.get("scenes", [])) >= 5: break
            except: pass
    if not data: raise RuntimeError("❌ Script failed")

    clips = []
    for i, s in enumerate(data["scenes"]):
        a_p, i_p = f"scene_{i}.mp3", f"scene_{i}.png"
        await generate_voice(s["narration"], a_p)
        audio = AudioFileClip(a_p)
        raw = fetch_image(" ".join(s["keywords"]))
        process_image(raw, i_p)
        clips.append(CompositeVideoClip([ImageClip(i_p).set_duration(audio.duration), subtitle_clip(s["narration"], audio.duration)]).set_audio(audio))

    video = concatenate_videoclips(clips, method="compose").subclip(0, min(MAX_DURATION, 60))
    if os.path.exists("background.mp3"):
        bg = loop_audio(AudioFileClip("background.mp3").volumex(0.08), video.duration)
        video = video.set_audio(CompositeAudioClip([video.audio, bg]))

    out_file = "shorts_final.mp4"
    video.write_videofile(out_file, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    # YouTube Upload
    token = json.loads(TOKEN_JSON) if TOKEN_JSON.strip().startswith("{") else json.loads(base64.b64decode(TOKEN_JSON))
    creds = Credentials.from_authorized_user_info(token)
    yt = build("youtube", "v3", credentials=creds)
    yt.videos().insert(part="snippet,status", body={
        "snippet": {"title": "🧠 " + data["title"][:90], "description": data["description"] + "\n#shorts", "categoryId": "28"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
    }, media_body=MediaFileUpload(out_file, resumable=True)).execute()

    used_topics.append(topic.lower()); save_json(USED_TOPICS_FILE, used_topics[-100:])
    if series_name: sm.increment(series_name)
    an.log(data["title"], topic)
    print("🚀 SUCCESS")

if __name__ == "__main__":
    asyncio.run(run())
