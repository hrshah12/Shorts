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

# Local Module Imports
from series_manager import SeriesManager
from analytics import Analytics

# ======================================================
# SETTINGS & ENV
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
    """Automatically detects which Gemini model your AI Studio key supports."""
    try:
        print("🔍 Scanning for available Gemini models...")
        # v1beta allows us to see the latest experimental models
        available = [m.name for m in client.models.list()]
        preferences = ["gemini-2.0-flash", "gemini-1.5-flash", "gemini-1.5-flash-8b"]
        
        for pref in preferences:
            for model_path in available:
                if pref in model_path:
                    model_id = model_path.split('/')[-1]
                    print(f"✅ Auto-detected: {model_id}")
                    return model_id
    except Exception as e:
        print(f"⚠️ Model discovery failed: {e}")
    return "gemini-1.5-flash" # Safe fallback

def safe_generate(client, prompt, model_id):
    """Retries with high delay to handle Free Tier RPM limits (Rate Limits)."""
    for attempt in range(5):
        try:
            return client.models.generate_content(model=model_id, contents=prompt)
        except errors.ClientError as e:
            if "429" in str(e):
                wait = 45 + (attempt * 30) 
                print(f"⚠️ Rate Limit (429). Quota Resetting... Waiting {wait}s...")
                time.sleep(wait)
            else: raise e
    raise RuntimeError("❌ Quota exhausted after multiple attempts.")

# ======================================================
# ASSET UTILITIES
# ======================================================
def load_json(path, default):
    if not os.path.exists(path): return default
    try: return json.load(open(path, "r"))
    except: return default

def save_json(path, data):
    with open(path, "w") as f: json.dump(data, f, indent=2)

def clean_text(t):
    # Remove markdown stars, brackets, and extra whitespace
    t = re.sub(r"[*_#]", "", t)
    t = re.sub(r"\[.*?\]", "", t)
    return re.sub(r"\s+", " ", t).strip()

def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))
    for api in ["pexels", "pixabay"]:
        try:
            if api == "pexels":
                r = requests.get("https://api.pexels.com/v1/search", headers=PEXELS_HEADERS,
                                 params={"query": query, "per_page": 10, "orientation": "portrait"}, timeout=10)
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
    return None # Fallback handled in process_image

def process_image(raw, out):
    if not raw:
        # Create a solid dark background if no image is found
        img = Image.new("RGB", VIDEO_SIZE, (20, 20, 20))
    else:
        open("temp.png", "wb").write(raw)
        img = Image.open("temp.png").convert("RGB")
    
    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]
    if w / h > target:
        nw = int(h * target); img = img.crop(((w - nw) // 2, 0, (w + nw) // 2, h))
    else:
        nh = int(w / target); img = img.crop((0, (h - nh) // 2, w, (h + nh) // 2))
    
    img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save(out)

async def generate_voice(text, out):
    try:
        # High quality neural voice
        tts = edge_tts.Communicate(clean_text(text), voice="en-US-ChristopherNeural", rate="+15%")
        await tts.save(out)
    except:
        engine = pyttsx3.init(); engine.save_to_file(clean_text(text), out); engine.runAndWait()

def subtitle_clip(text, duration):
    words = clean_text(text).split()
    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        d = ImageDraw.Draw(img)
        # Standard GitHub Actions font path
        font_p = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        try: font = ImageFont.truetype(font_p, 90)
        except: font = ImageFont.load_default()
        
        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        w = d.textbbox((0, 0), word, font=font)[2]
        x, y = (VIDEO_SIZE[0] - w) // 2, int(VIDEO_SIZE[1] * 0.75)
        
        # Text Glow/Shadow
        d.text((x+4, y+4), word, font=font, fill=(0,0,0))
        d.text((x, y), word, font=font, fill=(255,255,255))
        return np.array(img)
    return VideoClip(make_frame, duration=duration).fx(vfx.mask_color, color=[0, 0, 0], thr=10)

# ======================================================
# CORE LOGIC
# ======================================================
async def run():
    # Initialize with AI Studio config
    client = genai.Client(
        api_key=GEMINI_KEY,
        http_options={'api_version': 'v1beta'}
    )
    
    model_id = get_best_available_model(client)
    sm, an = SeriesManager(), Analytics()
    used_topics = load_json(USED_TOPICS_FILE, [])

    # Mandatory Pause for Free Tier
    print("⏳ Cooling down 30s before Topic Selection...")
    time.sleep(30)

    # 1. SELECT TOPIC (From your 3 Niches)
    niche = random.choice(["Human Biology", "Engineering Marvels", "Indian Mythology"])
    print(f"🎲 Selected Niche: {niche}")
    
    topic_prompt = f"""Give one unique, viral topic about {niche}. 
    Focus on wonder and facts. Avoid these: {used_topics[-30:]}.
    Provide ONLY the topic name."""
    
    topic_resp = safe_generate(client, topic_prompt, model_id)
    topic = topic_resp.text.strip()
    print(f"📌 Topic: {topic}")

    # Mandatory Pause
    print("⏳ Cooling down 30s before Script Generation...")
    time.sleep(30)

    # 2. GENERATE SCRIPT
    script_prompt = f"""Return ONLY valid JSON. Topic: {topic}. 
    Create a 5-scene documentary script. No lists, no markdown. 
    Structure: {{"title":"","description":"","scenes":[{"narration":"","keywords":[]}]}}"""
    
    script_resp = safe_generate(client, script_prompt, model_id)
    raw_json = re.search(r"\{.*\}", script_resp.text, re.S).group()
    data = json.loads(raw_json)

    # 3. GENERATE VIDEO ASSETS
    clips = []
    for i, s in enumerate(data["scenes"]):
        print(f"🎬 Processing Scene {i+1}/{len(data['scenes'])}...")
        a_p, i_p = f"s_{i}.mp3", f"s_{i}.png"
        
        await generate_voice(s["narration"], a_p)
        audio = AudioFileClip(a_p)
        
        img_data = fetch_image(f"{niche} { ' '.join(s['keywords'][:3]) }")
        process_image(img_data, i_p)
        
        # Combine Image + Subtitles
        img_clip = ImageClip(i_p).set_duration(audio.duration)
        sub_clip = subtitle_clip(s["narration"], audio.duration)
        clips.append(CompositeVideoClip([img_clip, sub_clip]).set_audio(audio))

    # 4. FINAL ASSEMBLY
    print("🎞️ Exporting Final Video...")
    final_video = concatenate_videoclips(clips, method="compose").subclip(0, MAX_DURATION)
    
    # Optional Background Music
    if os.path.exists("background.mp3"):
        bg_music = AudioFileClip("background.mp3").volumex(0.1).set_duration(final_video.duration)
        final_video = final_video.set_audio(CompositeAudioClip([final_video.audio, bg_music]))

    out_file = "shorts_final.mp4"
    final_video.write_videofile(out_file, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    # 5. YOUTUBE UPLOAD
    print("☁️ Uploading to YouTube...")
    try:
        # Handle both raw JSON and Base64 encoded token from Secrets
        token_str = TOKEN_JSON.strip()
        if token_str.startswith("{"):
            token_data = json.loads(token_str)
        else:
            token_data = json.loads(base64.b64decode(token_str))
            
        creds = Credentials.from_authorized_user_info(token_data)
        yt = build("youtube", "v3", credentials=creds)
        
        yt.videos().insert(part="snippet,status", body={
            "snippet": {
                "title": f"🧠 {data['title'][:85]}", 
                "description": f"{data['description']}\n\n#shorts #{niche.replace(' ', '')} #education",
                "categoryId": "27" # Education category
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        }, media_body=MediaFileUpload(out_file, resumable=True)).execute()
        
        # 6. SAVE STATE
        used_topics.append(topic.lower())
        save_json(USED_TOPICS_FILE, used_topics[-100:])
        an.log(data["title"], topic)
        print("🚀 UPLOAD SUCCESSFUL")
    except Exception as e:
        print(f"❌ Upload failed: {e}")

if __name__ == "__main__":
    asyncio.run(run())
