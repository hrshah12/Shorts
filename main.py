import os, json, asyncio, random, requests, numpy as np, re, base64, time
from google import genai
from google.genai import errors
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

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}
USED_TOPICS_FILE = "used_topics.json"
USED_IMAGES_FILE = "used_images.json"

# ======================================================
# MODEL DISCOVERY & SAFE GENERATE
# ======================================================
def get_best_available_model(client):
    try:
        available = [m.name for m in client.models.list()]
        preferences = ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-flash-8b"]
        for pref in preferences:
            for model_path in available:
                if pref in model_path:
                    return model_path.split('/')[-1]
    except Exception as e:
        print(f"⚠️ Discovery failed: {e}")
    return "gemini-1.5-flash"

def safe_generate(client, prompt, model_id):
    for attempt in range(5):
        try:
            return client.models.generate_content(model=model_id, contents=prompt)
        except errors.ClientError as e:
            if "429" in str(e):
                wait = (2 ** attempt) + random.uniform(0.5, 1.5)
                print(f"⚠️ Quota hit. Retrying in {wait:.1f}s...")
                time.sleep(wait)
            else: raise e
    raise RuntimeError("❌ Quota exhausted")

# ======================================================
# ASSET UTILS
# ======================================================
def load_json(path, default):
    if not os.path.exists(path): return default
    try: return json.load(open(path, "r"))
    except: return default

def save_json(path, data):
    with open(path, "w") as f: json.dump(data, f, indent=2)

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    return re.sub(r"\s+", " ", t).strip()

def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))
    for api in ["pexels", "pixabay"]:
        try:
            if api == "pexels":
                r = requests.get("https://api.pexels.com/v1/search", headers=PEXELS_HEADERS,
                                 params={"query": query, "per_page": 15, "orientation": "portrait"}, timeout=10)
                for p in r.json().get("photos", []):
                    if f"px_{p['id']}" not in used:
                        used.add(f"px_{p['id']}"); save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(p["src"]["large2x"]).content
            else:
                r = requests.get("https://pixabay.com/api/", params={"key": PIXABAY_KEY, "q": query, "orientation": "vertical"}, timeout=10)
                for h in r.json().get("hits", []):
                    if f"pb_{h['id']}" not in used:
                        used.add(f"pb_{h['id']}"); save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(h["largeImageURL"]).content
        except: pass
    raise RuntimeError(f"❌ No assets for: {query}")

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

async def generate_voice(text, out):
    try:
        tts = edge_tts.Communicate(clean_text(text), voice="en-US-ChristopherNeural", rate="+15%")
        await tts.save(out)
    except:
        engine = pyttsx3.init(); engine.save_to_file(clean_text(text), out); engine.runAndWait()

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
        x, y = (VIDEO_SIZE[0] - w) // 2, int(VIDEO_SIZE[1] * 0.7)
        d.text((x+5, y+5), word, font=font, fill=(0,0,0)); d.text((x, y), word, font=font, fill=(255,255,255))
        return np.array(img)
    return VideoClip(make_frame, duration=duration).fx(vfx.mask_color, color=[0, 0, 0], thr=10)

# ======================================================
# RUNNER
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    model_id = get_best_available_model(client)
    sm, an = SeriesManager(), Analytics()
    used_topics = load_json(USED_TOPICS_FILE, [])

    # Niche Logic
    niche = random.choice(["Human Biology", "Engineering Marvels", "Indian Mythology"])
    topic_prompt = f"Give one specific topic about {niche}. Avoid these: {used_topics[-30:]}. Example: 'The way the human heart pumps' or 'The engineering of the Burj Khalifa'."
    
    topic_resp = safe_generate(client, topic_prompt, model_id)
    topic = topic_resp.text.strip()

    script_prompt = f"Return ONLY valid JSON. Topic: {topic}. Create a 5-scene dramatic short script. Structure: {{\"title\":\"\",\"description\":\"\",\"scenes\":[{{\"narration\":\"\",\"keywords\":[]}}]}}"
    script_resp = safe_generate(client, script_prompt, model_id)
    data = json.loads(re.search(r"\{.*\}", script_resp.text, re.S).group())

    clips = []
    for i, s in enumerate(data["scenes"]):
        a_p, i_p = f"s_{i}.mp3", f"s_{i}.png"
        await generate_voice(s["narration"], a_p)
        audio = AudioFileClip(a_p)
        process_image(fetch_image(" ".join(s["keywords"])), i_p)
        clips.append(CompositeVideoClip([ImageClip(i_p).set_duration(audio.duration), subtitle_clip(s["narration"], audio.duration)]).set_audio(audio))

    final_v = concatenate_videoclips(clips, method="compose").subclip(0, MAX_DURATION)
    final_v.write_videofile("out.mp4", fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    # YouTube Upload
    token = json.loads(base64.b64decode(TOKEN_JSON)) if not TOKEN_JSON.startswith("{") else json.loads(TOKEN_JSON)
    creds = Credentials.from_authorized_user_info(token)
    yt = build("youtube", "v3", credentials=creds)
    yt.videos().insert(part="snippet,status", body={
        "snippet": {"title": data["title"][:90], "description": data["description"] + f"\n#shorts #{niche.replace(' ', '')}", "categoryId": "27"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
    }, media_body=MediaFileUpload("out.mp4", resumable=True)).execute()

    used_topics.append(topic.lower()); save_json(USED_TOPICS_FILE, used_topics[-100:])
    print(f"🚀 Success: {topic}")

if __name__ == "__main__":
    asyncio.run(run())
