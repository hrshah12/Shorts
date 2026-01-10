import os, json, asyncio, random, requests, numpy as np, re, base64, time
from google import genai
from google.genai import errors, types
from PIL import Image, ImageDraw, ImageFont
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip,
    CompositeAudioClip, vfx
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials

# ======================================================
# CONFIGURATION
# ======================================================
VIDEO_SIZE = (1080, 1920)
FPS = 24
BITRATE = "10M"
MAX_DURATION = 58.0

GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

USED_TOPICS_FILE = "used_topics.json"

# ======================================================
# TOPIC POOL
# ======================================================
TOPIC_POOL = {
    "Human Biology": [
        "The Brain's Electrical Speed", "How DNA Stores Data", "The Heart's Pumping Power",
        "Neuroplasticity: How Your Brain Rewires", "The Speed of a Sneeze", "Why We Dream",
        "The Gut-Brain Connection", "White Blood Cells vs Viruses", "How Lungs Filter Air",
        "Strength of Human Enamel", "How Eyes See Color", "The Mystery of Epigenetics"
    ],
    "Engineering Marvels": [
        "Burj Khalifa's Foundation", "How Maglev Trains Float", "The Panama Canal Locks",
        "James Webb Telescope Mirror", "Akashi Kailyo Bridge", "Large Hadron Collider",
        "Engineering of the ISS", "Millau Viaduct", "Aircraft Carrier Launchers",
        "Palm Jumeirah Construction", "Three Gorges Dam", "Bailong Elevator"
    ],
    "Indian Mythology": [
        "Sudarshana Chakra Power", "Hanuman's Leap to the Sun", "The Samudra Manthan",
        "Legend of Matsya Avatar", "Kurukshetra War Formations", "Durga's Ten Weapons",
        "The Descent of the Ganges", "The Curse of the Pandavas", "Kailasa Temple Architecture",
        "Shiva’s Tandava Dance", "The Ram Setu Bridge", "10 Avatars of Vishnu"
    ]
}

# ======================================================
# API & MODEL UTILS (Stable v1)
# ======================================================
def get_client():
    # Switching to 'v1' for stable GA models
    return genai.Client(api_key=GEMINI_KEY, http_options=types.HttpOptions(api_version="v1"))

def get_real_model_name(client):
    """Detects available models, prioritizing stable gemini-2.5-flash-lite."""
    try:
        available = [m.name for m in client.models.list()]
        # Prioritize the stable 2.5 Flash Lite
        preferences = [
            "models/gemini-2.5-flash-lite", 
            "models/gemini-2.0-flash-lite", 
            "models/gemini-1.5-flash"
        ]
        for pref in preferences:
            if any(pref in m for m in available): 
                print(f"✅ Stable Model Detected: {pref}")
                return pref
        return available[0]
    except Exception as e:
        print(f"⚠️ Model list failed: {e}")
        return "models/gemini-1.5-flash"

def safe_generate(client, prompt, model_name):
    for attempt in range(5):
        try:
            return client.models.generate_content(model=model_name, contents=prompt)
        except errors.ClientError as e:
            if "429" in str(e):
                wait = 65 + (attempt * 30)
                print(f"⚠️ Throttled (429). Waiting {wait}s...")
                time.sleep(wait)
            else: raise e
    raise RuntimeError("❌ Quota exhausted")

# ======================================================
# ASSET UTILS
# ======================================================
def fetch_image(query):
    try:
        r = requests.get(f"https://api.pexels.com/v1/search?query={query}&orientation=portrait&per_page=1", 
                         headers={"Authorization": PEXELS_KEY}).json()
        if r.get("photos"): return requests.get(r["photos"][0]["src"]["large2x"]).content
    except: pass
    return None

def process_image(raw, out):
    if raw:
        with open("temp_img.jpg", "wb") as f: f.write(raw)
        img = Image.open("temp_img.jpg").convert("RGB")
    else:
        img = Image.new("RGB", VIDEO_SIZE, (20,20,20))
    
    w, h = img.size
    target = 1080/1920
    if w/h > target:
        nw = int(h*target); img = img.crop(((w-nw)//2, 0, (w+nw)//2, h))
    else:
        nh = int(w/target); img = img.crop((0, (h-nh)//2, w, (h+nh)//2))
    img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save(out)

async def generate_voice(text, out):
    import edge_tts
    # Christopher is a authoritative documentary-style voice
    await edge_tts.Communicate(text, "en-US-ChristopherNeural").save(out)

def subtitle_clip(text, duration):
    words = text.split()
    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        d = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 95)
        except: font = ImageFont.load_default()
        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        w = d.textbbox((0, 0), word, font=font)[2]
        # Styled subtitle at 75% screen height
        d.text(((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]*0.75), word, font=font, fill=(255,255,255), stroke_width=2, stroke_fill=(0,0,0))
        return np.array(img)
    return VideoClip(make_frame, duration=duration).fx(vfx.mask_color, color=[0, 0, 0], thr=10)

# ======================================================
# RUNNER
# ======================================================
async def run():
    client = get_client()
    model_name = get_real_model_name(client)
    
    # 1. Topic
    used = json.load(open(USED_TOPICS_FILE)) if os.path.exists(USED_TOPICS_FILE) else []
    niche = random.choice(list(TOPIC_POOL.keys()))
    topic = random.choice([t for t in TOPIC_POOL[niche] if t not in used] or TOPIC_POOL[niche])
    
    print(f"🎬 Niche: {niche} | Topic: {topic}")
    time.sleep(60) # RPM safety

    # 2. Script
    prompt = f"Return ONLY JSON. Topic: {topic}. Create 5-scene script. Structure: {{\"title\":\"\",\"description\":\"\",\"scenes\":[{{\"narration\":\"\",\"search\":\"\"}}]}}"
    resp = safe_generate(client, prompt, model_name)
    data = json.loads(re.search(r"\{.*\}", resp.text, re.DOTALL).group())

    # 3. Video Composition
    clips = []
    current_time = 0
    sfx_clips = []

    for i, s in enumerate(data["scenes"]):
        print(f"📹 Scene {i+1}...")
        a_p, i_p = f"a_{i}.mp3", f"i_{i}.jpg"
        await generate_voice(s["narration"], a_p)
        audio = AudioFileClip(a_p)
        process_image(fetch_image(f"{niche} {s['search']}"), i_p)
        
        img_clip = ImageClip(i_p).set_duration(audio.duration)
        sub_clip = subtitle_clip(s["narration"], audio.duration)
        clips.append(CompositeVideoClip([img_clip, sub_clip]).set_audio(audio))
        
        # Insert SFX
        if i > 0:
            sfx_file = random.choice(["glitch.mp3", "heartbeat.mp3"])
            if os.path.exists(sfx_file):
                sfx = AudioFileClip(sfx_file).set_start(current_time - 0.1).volumex(0.2)
                sfx_clips.append(sfx)
        
        current_time += audio.duration

    # 4. Final Mixing
    final_v = concatenate_videoclips(clips, method="compose").subclip(0, MAX_DURATION)
    
    # Music Logic
    bg_file = "dark_drone.mp3" if niche == "Indian Mythology" else "background.mp3"
    audio_tracks = [final_v.audio] + sfx_clips
    
    if os.path.exists(bg_file):
        bg = AudioFileClip(bg_file).volumex(0.12).set_duration(final_v.duration)
        audio_tracks.append(bg)
        
    final_v = final_v.set_audio(CompositeAudioClip(audio_tracks))

    # 5. Export & Upload
    out = "shorts_final.mp4"
    final_v.write_videofile(out, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")
    
    try:
        token_str = TOKEN_JSON.strip()
        token_data = json.loads(token_str) if token_str.startswith("{") else json.loads(base64.b64decode(token_str))
        yt = build("youtube", "v3", credentials=Credentials.from_authorized_user_info(token_data))
        
        yt.videos().insert(part="snippet,status", body={
            "snippet": {
                "title": f"🧠 {data['title'][:85]}", 
                "description": data["description"] + f"\n\n#shorts #{niche.replace(' ','')}",
                "categoryId":"27"
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        }, media_body=MediaFileUpload(out, resumable=True)).execute()
        
        used.append(topic)
        json.dump(used[-100:], open(USED_TOPICS_FILE, "w"))
        print("🚀 DONE")
    except Exception as e:
        print(f"❌ Upload Error: {e}")

if __name__ == "__main__":
    asyncio.run(run())
