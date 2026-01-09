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
from series_manager import SeriesManager
from analytics import Analytics

# --- GLOBAL SETTINGS ---
VIDEO_SIZE = (1080, 1920)
FPS = 30
BITRATE = "10M"
MAX_DURATION = 58.0

# --- ENV LOAD ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

if not GEMINI_KEY or not TOKEN_JSON:
    raise RuntimeError("❌ Missing GEMINI_KEY or TOKEN_JSON in GitHub Secrets")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}
USED_TOPICS_FILE = "used_topics.json"
USED_IMAGES_FILE = "used_images.json"

# --- CORE UTILS ---
def load_json(path, default):
    if not os.path.exists(path): return default
    try: return json.load(open(path))
    except: return default

def save_json(path, data):
    with open(path, "w") as f: json.dump(data, f, indent=2)

def clean_text(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    return re.sub(r"\s+", " ", t).strip()

def loop_audio(audio, duration):
    if audio.duration >= duration: return audio.subclip(0, duration)
    loops = int(np.ceil(duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, duration)

# --- IMAGE ENGINE ---
def fetch_image(query):
    used = set(load_json(USED_IMAGES_FILE, []))
    for api in ["pexels", "pixabay"]:
        try:
            if api == "pexels":
                r = requests.get("https://api.pexels.com/v1/search", headers=PEXELS_HEADERS,
                                 params={"query": query, "per_page": 10, "orientation": "portrait"}, timeout=10)
                for p in r.json().get("photos", []):
                    if f"px_{p['id']}" not in used:
                        used.add(f"px_{p['id']}")
                        save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(p["src"]["large2x"]).content
            else:
                r = requests.get("https://pixabay.com/api/", params={"key": PIXABAY_KEY, "q": query, "orientation": "vertical"}, timeout=10)
                for h in r.json().get("hits", []):
                    if f"pb_{h['id']}" not in used:
                        used.add(f"pb_{h['id']}")
                        save_json(USED_IMAGES_FILE, list(used))
                        return requests.get(h["largeImageURL"]).content
        except: pass
    raise RuntimeError(f"❌ Assets exhausted for: {query}")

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
    img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save(out)
    return out

# --- VOICE ENGINE ---
async def generate_voice(text, out):
    clean = clean_text(text)
    try:
        tts = edge_tts.Communicate(clean, voice="en-US-ChristopherNeural", rate="+15%")
        await tts.save(out)
    except:
        print("⚠️ Edge TTS failed, using fallback pyttsx3")
        engine = pyttsx3.init(); engine.save_to_file(clean, out); engine.runAndWait()

# --- SUBTITLE ENGINE ---
def subtitle_clip(text, duration):
    words = clean_text(text).split()
    def make_frame(t):
        img = Image.new("RGBA", VIDEO_SIZE, (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        # GitHub standard font path
        font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        try: font = ImageFont.truetype(font_path, 85)
        except: font = ImageFont.load_default()
        
        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        w = d.textbbox((0, 0), word, font=font)[2]
        x, y = (VIDEO_SIZE[0] - w) // 2, int(VIDEO_SIZE[1] * 0.7)
        
        d.text((x+5, y+5), word, font=font, fill=(0,0,0,180)) # Outline/Shadow
        d.text((x, y), word, font=font, fill=(255, 255, 255, 255))
        return np.array(img)
    return VideoClip(make_frame, duration=duration)

# --- MAIN EXECUTION ---
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    sm = SeriesManager()
    an = Analytics()
    used_topics = load_json(USED_TOPICS_FILE, [])

    # Topic Picker
    series_name, part = sm.get_active_info()
    context = f"Part {part} of the series '{series_name}'" if series_name else "a niche historical event"
    
    topic_prompt = f"Give one unique historical war or world event, human biology, human history, engineering marvel, most complex things and how it works. Avoid: {used_topics[-30:]}"
    topic = client.models.generate_content(model="gemini-1.5-flash", contents=topic_prompt).text.strip()

    # Script Generation
    script_prompt = f"""Return ONLY VALID JSON. Structure: {{"title":"","description":"","scenes":[{"narration":"","keywords":[]}]}}
    Topic: {topic}. Style: Dramatic Documentary. No generic AI intros. {context}."""
    
    raw_response = client.models.generate_content(model="gemini-1.5-flash", contents=script_prompt).text
    clean_json = re.search(r"\{.*\}", raw_response, re.S).group()
    data = json.loads(clean_json)
    
    clips = []
    for i, s in enumerate(data["scenes"]):
        a_p, i_p = f"s_{i}.mp3", f"s_{i}.png"
        await generate_voice(s["narration"], a_p)
        audio = AudioFileClip(a_p)
        
        img_data = fetch_image(" ".join(s["keywords"]))
        process_image(img_data, i_p)
        
        base = ImageClip(i_p).set_duration(audio.duration).fx(vfx.lum_contrast, 0, 0.05)
        subs = subtitle_clip(s["narration"], audio.duration)
        clips.append(CompositeVideoClip([base, subs]).set_audio(audio))

    # Video Assembly
    video = concatenate_videoclips(clips, method="compose").subclip(0, MAX_DURATION)
    audio_tracks = [video.audio]
    if os.path.exists("background.mp3"):
        audio_tracks.append(loop_audio(AudioFileClip("background.mp3").volumex(0.12), video.duration))
    
    final_video = video.set_audio(CompositeAudioClip(audio_tracks))
    final_video.write_videofile("output.mp4", fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    # YouTube Upload
    try:
        decoded_token = json.loads(base64.b64decode(TOKEN_JSON)) if not TOKEN_JSON.startswith("{") else json.loads(TOKEN_JSON)
        creds = Credentials.from_authorized_user_info(decoded_token)
        yt = build("youtube", "v3", credentials=creds)
        
        yt.videos().insert(part="snippet,status", body={
            "snippet": {"title": data["title"][:100], "description": data["description"] + "\n#shorts #history", "categoryId": "22"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        }, media_body=MediaFileUpload("output.mp4", resumable=True)).execute()
        
        # Save State
        used_topics.append(topic.lower())
        save_json(USED_TOPICS_FILE, used_topics)
        if series_name: sm.increment(series_name)
        an.log(data["title"], topic)
        print("✅ Short Uploaded Successfully")
    except Exception as e:
        print(f"❌ Upload Failed: {e}")

if __name__ == "__main__":
    asyncio.run(run())


