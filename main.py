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
# TOPIC POOL (30+ Topics)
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
        "James Webb Telescope Mirror", "Akashi Kaikyo Bridge", "Large Hadron Collider",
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
# CORE UTILS
# ======================================================
def get_client():
    return genai.Client(
        api_key=GEMINI_KEY,
        http_options=types.HttpOptions(api_version="v1beta")
    )

def safe_generate(client, prompt):
    for attempt in range(5):
        try:
            return client.models.generate_content(model="gemini-1.5-flash", contents=prompt)
        except errors.ClientError as e:
            if "429" in str(e):
                wait_time = 65 + (attempt * 30)
                print(f"⚠️ Rate limited. Waiting {wait_time}s...")
                time.sleep(wait_time)
            else: raise e
    raise RuntimeError("❌ Quota exhausted.")

def fetch_image(query):
    try:
        headers = {"Authorization": PEXELS_KEY}
        url = f"https://api.pexels.com/v1/search?query={query}&orientation=portrait&per_page=1"
        r = requests.get(url, headers=headers).json()
        if r.get("photos"):
            return requests.get(r["photos"][0]["src"]["large2x"]).content
    except: pass
    return None

def process_image(raw_bytes, output_path):
    if not raw_bytes:
        img = Image.new("RGB", VIDEO_SIZE, (20, 20, 20))
    else:
        with open("temp_img.jpg", "wb") as f: f.write(raw_bytes)
        img = Image.open("temp_img.jpg").convert("RGB")
    
    w, h = img.size
    target_ratio = 1080 / 1920
    if w / h > target_ratio:
        new_w = int(h * target_ratio)
        img = img.crop(((w - new_w) // 2, 0, (w + new_w) // 2, h))
    else:
        new_h = int(w / target_ratio)
        img = img.crop((0, (h - new_h) // 2, w, (h + new_h) // 2))
    
    img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save(output_path)

async def generate_voice(text, output_path):
    communicate = edge_tts.Communicate(text, "en-US-ChristopherNeural")
    await communicate.save(output_path)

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
        d.text(((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]*0.75), word, font=font, fill=(255,255,255))
        return np.array(img)
    return VideoClip(make_frame, duration=duration).fx(vfx.mask_color, color=[0, 0, 0], thr=10)

# ======================================================
# MAIN EXECUTION
# ======================================================
async def run():
    if not GEMINI_KEY or not TOKEN_JSON:
        raise ValueError("❌ Missing GEMINI_KEY or TOKEN_JSON in Environment Variables")
        
    client = get_client()
    
    # 1. Local Topic Selection
    if not os.path.exists(USED_TOPICS_FILE):
        with open(USED_TOPICS_FILE, "w") as f: json.dump([], f)
    
    with open(USED_TOPICS_FILE, "r") as f:
        used_topics = json.load(f)

    niche = random.choice(list(TOPIC_POOL.keys()))
    # Filter out used topics if possible
    available = [t for t in TOPIC_POOL[niche] if t not in used_topics]
    topic = random.choice(available if available else TOPIC_POOL[niche])
    
    print(f"🎬 Niche: {niche} | Topic: {topic}")

    # 2. Quota Cooldown
    print("⏳ Cooling down 60s for RPM...")
    time.sleep(60)

    # 3. Script Generation
    prompt = f"Return ONLY valid JSON. Topic: {topic}. Create a 5-scene script. Structure: {{\"title\":\"\",\"description\":\"\",\"scenes\":[{{\"narration\":\"\",\"search_term\":\"\"}}]}}"
    response = safe_generate(client, prompt)
    clean_json = re.search(r"\{.*\}", response.text, re.DOTALL).group()
    data = json.loads(clean_json)

    # 4. Processing Scenes
    video_clips = []
    for i, scene in enumerate(data["scenes"]):
        print(f"📹 Scene {i+1}/{len(data['scenes'])}...")
        a_p, i_p = f"a_{i}.mp3", f"i_{i}.jpg"
        
        await generate_voice(scene["narration"], a_p)
        audio = AudioFileClip(a_p)
        
        img_bytes = fetch_image(f"{niche} {scene['search_term']}")
        process_image(img_bytes, i_p)
        
        img_clip = ImageClip(i_p).set_duration(audio.duration)
        sub_clip = subtitle_clip(scene["narration"], audio.duration)
        video_clips.append(CompositeVideoClip([img_clip, sub_clip]).set_audio(audio))

    # 5. Export
    out_file = "final_shorts.mp4"
    final_video = concatenate_videoclips(video_clips, method="compose").subclip(0, MAX_DURATION)
    final_video.write_videofile(out_file, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")
    
    # 6. YOUTUBE UPLOAD
    print("☁️ Uploading to YouTube...")
    try:
        # Decode Token
        token_str = TOKEN_JSON.strip()
        if token_str.startswith("{"):
            token_data = json.loads(token_str)
        else:
            token_data = json.loads(base64.b64decode(token_str))
            
        creds = Credentials.from_authorized_user_info(token_data)
        yt = build("youtube", "v3", credentials=creds)
        
        yt.videos().insert(
            part="snippet,status",
            body={
                "snippet": {
                    "title": f"🧠 {data['title'][:85]}", 
                    "description": f"{data['description']}\n\n#shorts #{niche.replace(' ', '')}",
                    "categoryId": "27"
                },
                "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
            },
            media_body=MediaFileUpload(out_file, resumable=True)
        ).execute()
        
        # Save used topic
        used_topics.append(topic)
        with open(USED_TOPICS_FILE, "w") as f:
            json.dump(used_topics[-100:], f)
            
        print("🚀 UPLOAD SUCCESSFUL")
    except Exception as e:
        print(f"❌ Upload failed: {e}")

if __name__ == "__main__":
    asyncio.run(run())
