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
TOKEN_JSON = os.getenv("TOKEN_JSON")

USED_TOPICS_FILE = "used_topics.json"

# ======================================================
# TOPIC POOL
# ======================================================
TOPIC_POOL = {
    "Human Biology": [
        "The Brain's Electrical Speed", "How DNA Stores Data", "Neuroplasticity", 
        "The Speed of a Sneeze", "Why We Dream", "The Gut-Brain Connection"
    ],
    "Engineering Marvels": [
        "Burj Khalifa's Foundation", "How Maglev Trains Float", "The Panama Canal Locks",
        "James Webb Telescope Mirror", "Akashi Kaikyo Bridge", "Large Hadron Collider"
    ],
    "Indian Mythology": [
        "Sudarshana Chakra Power", "Hanuman's Leap to the Sun", "Samudra Manthan",
        "Matsya Avatar", "Kurukshetra War Formations", "Kailasa Temple Design"
    ]
}

# ======================================================
# API UTILS (Stable v1 + Gemini 2.5 Flash Lite)
# ======================================================
def get_client():
    # Explicitly using 'v1' for GA models
    return genai.Client(
        api_key=GEMINI_KEY, 
        http_options=types.HttpOptions(api_version="v1")
    )

def safe_generate(client, prompt, model_name="gemini-2.5-flash-lite"):
    """Robust handling for Free Tier 15 RPM / 1000 RPD limits."""
    for attempt in range(5):
        try:
            return client.models.generate_content(model=model_name, contents=prompt)
        except errors.ClientError as e:
            if "429" in str(e):
                # Backoff starts at 90s to ensure the 60s window resets
                wait = 90 + (attempt * 60)
                print(f"⚠️ Limit reached. Sleeping {wait}s...")
                time.sleep(wait)
            else:
                raise e
    raise RuntimeError("❌ Quota exhausted for today.")

# ======================================================
# ASSET UTILS
# ======================================================
def fetch_image(query):
    try:
        url = f"https://api.pexels.com/v1/search?query={query}&orientation=portrait&per_page=1"
        r = requests.get(url, headers={"Authorization": PEXELS_KEY}, timeout=15).json()
        if r.get("photos"):
            return requests.get(r["photos"][0]["src"]["large2x"]).content
    except: pass
    return None

def process_image(raw, out):
    if raw:
        with open("temp.jpg", "wb") as f: f.write(raw)
        img = Image.open("temp.jpg").convert("RGB")
    else:
        img = Image.new("RGB", VIDEO_SIZE, (30,30,30))
    
    # Aspect Ratio Crop (9:16)
    w, h = img.size
    target = 1080/1920
    if w/h > target:
        nw = int(h*target); img = img.crop(((w-nw)//2, 0, (w+nw)//2, h))
    else:
        nh = int(w/target); img = img.crop((0, (h-nh)//2, w, (h+nh)//2))
    img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save(out)

async def generate_voice(text, out):
    import edge_tts
    await edge_tts.Communicate(text, "en-US-ChristopherNeural").save(out)

def subtitle_clip(text, duration):
    words = text.split()
    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        d = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 90)
        except: font = ImageFont.load_default()
        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        w = d.textbbox((0, 0), word, font=font)[2]
        # Draw text at 75% height
        d.text(((VIDEO_SIZE[0]-w)//2, 1440), word, font=font, fill=(255,255,255), stroke_width=3, stroke_fill=(0,0,0))
        return np.array(img)
    return VideoClip(make_frame, duration=duration).fx(vfx.mask_color, color=[0, 0, 0], thr=10)

# ======================================================
# ENGINE
# ======================================================
async def run():
    client = get_client()
    
    # 1. Selection
    used = json.load(open(USED_TOPICS_FILE)) if os.path.exists(USED_TOPICS_FILE) else []
    niche = random.choice(list(TOPIC_POOL.keys()))
    topic = random.choice([t for t in TOPIC_POOL[niche] if t not in used] or TOPIC_POOL[niche])
    
    print(f"🎬 Niche: {niche} | Topic: {topic}")
    time.sleep(60) # Initial safety pause

    # 2. Stable Generation
    prompt = f"Return JSON ONLY. Topic: {topic}. 4 scenes. Structure: {{\"title\":\"\",\"description\":\"\",\"scenes\":[{{\"narration\":\"\",\"search\":\"\"}}]}}"
    resp = safe_generate(client, prompt)
    data = json.loads(re.search(r"\{.*\}", resp.text, re.DOTALL).group())

    # 3. Build Video
    clips = []
    curr_time = 0
    sfx_clips = []

    for i, s in enumerate(data["scenes"]):
        print(f"📹 Scene {i+1}...")
        a_p, i_p = f"a_{i}.mp3", f"i_{i}.jpg"
        await generate_voice(s["narration"], a_p)
        audio = AudioFileClip(a_p)
        process_image(fetch_image(f"{niche} {s['search']}"), i_p)
        
        main_clip = CompositeVideoClip([
            ImageClip(i_p).set_duration(audio.duration),
            subtitle_clip(s["narration"], audio.duration)
        ]).set_audio(audio)
        clips.append(main_clip)

        # Transition SFX
        if i > 0 and os.path.exists("glitch.mp3"):
            sfx_clips.append(AudioFileClip("glitch.mp3").set_start(curr_time - 0.1).volumex(0.2))
        curr_time += audio.duration

    # 4. Final Mix
    final_v = concatenate_videoclips(clips, method="compose").subclip(0, MAX_DURATION)
    bg_music = "dark_drone.mp3" if niche == "Indian Mythology" else "background.mp3"
    
    audio_tracks = [final_v.audio] + sfx_clips
    if os.path.exists(bg_music):
        audio_tracks.append(AudioFileClip(bg_music).volumex(0.12).set_duration(final_v.duration))
    
    final_v = final_v.set_audio(CompositeAudioClip(audio_tracks))
    out_file = "shorts_final.mp4"
    final_v.write_videofile(out_file, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    # 5. YouTube Upload
    try:
        raw_token = TOKEN_JSON.strip()
        t_data = json.loads(raw_token) if raw_token.startswith("{") else json.loads(base64.b64decode(raw_token))
        yt = build("youtube", "v3", credentials=Credentials.from_authorized_user_info(t_data))
        
        yt.videos().insert(part="snippet,status", body={
            "snippet": {
                "title": f"🧠 {data['title'][:85]}",
                "description": data["description"] + f"\n\n#shorts #{niche.replace(' ','')}",
                "categoryId": "27"
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        }, media_body=MediaFileUpload(out_file, resumable=True)).execute()
        
        used.append(topic)
        json.dump(used[-100:], open(USED_TOPICS_FILE, "w"))
        print("🚀 SUCCESS")
    except Exception as e:
        print(f"❌ Upload Error: {e}")

if __name__ == "__main__":
    asyncio.run(run())
