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

# Local Module Imports (Ensure these files exist in your repo)
from series_manager import SeriesManager
from analytics import Analytics

# ======================================================
# GLOBAL SETTINGS & ENV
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
    raise RuntimeError("❌ Missing GEMINI_KEY or TOKEN_JSON in GitHub Secrets")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}
USED_TOPICS_FILE = "used_topics.json"
USED_IMAGES_FILE = "used_images.json"

# ======================================================
# UTILITIES
# ======================================================
def load_json(path, default):
    if not os.path.exists(path): return default
    try:
        with open(path, "r") as f: return json.load(f)
    except: return default

def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    t = re.sub(r"\(.*?\)", "", t)
    return re.sub(r"\s+", " ", t).strip()

def loop_audio(audio, duration):
    if audio.duration >= duration: return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, duration)

# ======================================================
# ASSET FETCHING (NO FALLBACK, HARD FAIL)
# ======================================================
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
                        used.add(pid)
                        save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(p["src"]["large2x"]).content
            else:
                r = requests.get("https://pixabay.com/api/", 
                                 params={"key": PIXABAY_KEY, "q": query, "orientation": "vertical", "per_page": 15}, timeout=10)
                for h in r.json().get("hits", []):
                    pid = f"pixabay_{h['id']}"
                    if pid not in used:
                        used.add(pid)
                        save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(h["largeImageURL"]).content
        except: pass
    raise RuntimeError(f"❌ No image found for: {query}")

def process_image(raw, out):
    with open("temp.png", "wb") as f: f.write(raw)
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
# VOICE & SUBTITLES
# ======================================================
async def generate_voice(text, out):
    clean = clean_text(text).replace(". ", ".\n")
    try:
        tts = edge_tts.Communicate(clean, voice="en-US-ChristopherNeural", rate="+16%", pitch="-4Hz")
        await tts.save(out)
    except:
        engine = pyttsx3.init()
        engine.setProperty("rate", 165)
        engine.save_to_file(clean, out)
        engine.runAndWait()

def subtitle_clip(text, duration):
    words = clean_text(text).split()
    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        d = ImageDraw.Draw(img)
        # GitHub Actions Ubuntu path for fonts
        font_p = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        try: font = ImageFont.truetype(font_p, 85)
        except: font = ImageFont.load_default()
        
        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        w = d.textbbox((0, 0), word, font=font)[2]
        x, y = (VIDEO_SIZE[0] - w) // 2, int(VIDEO_SIZE[1] * 0.65)
        
        d.text((x + 4, y + 4), word, font=font, fill=(0, 0, 0)) # Shadow
        d.text((x, y), word, font=font, fill=(255, 255, 255)) # White Text
        return np.array(img)
    return VideoClip(make_frame, duration=duration).fx(vfx.mask_color, color=[0, 0, 0], thr=10)

# ======================================================
# CORE GENERATION
# ======================================================
def get_script(client, topic, context_str):
    prompt = f"""Return ONLY valid JSON.
{{"title":"","description":"","scenes":[{"narration":"","keywords":[]}]}}
Rules: Documentary style, No numbering, No lists. {context_str}.
Topic: {topic}. Minimum 5 scenes."""
    
    for _ in range(4):
        # Corrected for google-genai library and 2.0-flash model
        raw = client.models.generate_content(model="gemini-2.0-flash", contents=prompt).text
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                data = json.loads(m.group())
                if len(data.get("scenes", [])) >= 5: return data
            except: pass
    raise RuntimeError("❌ Script generation failed")

async def run():
    # Initialize Clients
    client = genai.Client(api_key=GEMINI_KEY)
    sm, an = SeriesManager(), Analytics()
    used_topics = load_json(USED_TOPICS_FILE, [])

    # 1. Select Topic
    topic = None
    series_name, part = sm.get_active_info()
    context_str = f"Part {part} of the series '{series_name}'" if series_name else "Standalone documentary"

    for _ in range(6):
        candidate = client.models.generate_content(
            model="gemini-2.0-flash", 
            contents=f"Give one real historical war or major world event name. Avoid: {used_topics[-20:]}"
        ).text.strip()
        if candidate.lower() not in used_topics:
            topic = candidate
            break
    if not topic: raise RuntimeError("❌ Topic exhausted")

    # 2. Generate Script & Assets
    data = get_script(client, topic, context_str)
    clips = []

    for i, s in enumerate(data["scenes"]):
        a_p, i_p = f"scene_{i}.mp3", f"scene_{i}.png"
        await generate_voice(s["narration"], a_p)
        audio = AudioFileClip(a_p)
        
        raw_img = fetch_image(" ".join(s["keywords"]))
        process_image(raw_img, i_p)
        
        base = ImageClip(i_p).set_duration(audio.duration)
        subs = subtitle_clip(s["narration"], audio.duration)
        clips.append(CompositeVideoClip([base, subs]).set_audio(audio))

    # 3. Assemble Final Video
    video = concatenate_videoclips(clips, method="compose").subclip(0, min(MAX_DURATION, 60))
    layers = [video.audio]
    if os.path.exists("background.mp3"):
        layers.append(loop_audio(AudioFileClip("background.mp3").volumex(0.08), video.duration))
    
    video = video.set_audio(CompositeAudioClip(layers))
    out_file = "shorts_final.mp4"
    video.write_videofile(out_file, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    # 4. YouTube Upload (Reference Logic)
    # Handles both raw JSON and Base64 encoded strings from GitHub Secrets
    token_str = TOKEN_JSON.strip()
    if token_str.startswith("{"):
        token_data = json.loads(token_str)
    else:
        token_data = json.loads(base64.b64decode(token_str))
        
    creds = Credentials.from_authorized_user_info(token_data)
    yt = build("youtube", "v3", credentials=creds)
    
    yt.videos().insert(part="snippet,status", body={
        "snippet": {
            "title": "🧠 " + data["title"][:90], # Title limit check
            "description": data["description"] + "\n\n#shorts #history #documentary",
            "categoryId": "28"
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
    }, media_body=MediaFileUpload(out_file, resumable=True)).execute()

    # 5. Save State & Analytics
    used_topics.append(topic.lower())
    save_json(USED_TOPICS_FILE, used_topics[-100:])
    if series_name: sm.increment(series_name)
    an.log(data["title"], topic)
    print("🚀 SHORT UPLOADED SUCCESSFULLY")

if __name__ == "__main__":
    asyncio.run(run())
