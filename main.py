import os, json, asyncio, random, requests, numpy as np
import base64, pickle
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip,
    CompositeAudioClip, concatenate_audioclips
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# ======================================================
# GLOBAL SETTINGS
# ======================================================
VIDEO_SIZE = (1080, 1920)
FPS = 30
BITRATE = "10M"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

if not GEMINI_KEY or not TOKEN_JSON:
    raise RuntimeError("❌ Critical Environment Variables (GEMINI_KEY or TOKEN_JSON) Missing")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

TOPICS = [
    "deep space mysteries", "alien civilizations", "hidden human history",
    "how the human body works", "engineering marvels humans built",
    "how animals survive daily life"
]

KEYWORDS = {
    "red": {"alien","unknown","forbidden","never","impossible","warning","death","void","dark","kill","ghost","danger"},
    "yellow": {"planet","engine","brain","signal","structure","ancient","discovery","secret","gold","warning"}
}

GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "minItems": 5, "maxItems": 7,
            "items": {
                "type": "OBJECT",
                "properties": {
                    "text": {"type": "STRING"},
                    "search_queries": {"type": "ARRAY", "items": {"type": "STRING"}}
                },
                "required": ["text","search_queries"]
            }
        }
    },
    "required": ["title","description","scenes"]
}

# ======================================================
# ASSET HELPERS
# ======================================================
def get_fallback():
    path = os.path.join(BASE_DIR, "auto_fallback.jpg")
    if not os.path.exists(path):
        Image.new("RGB", VIDEO_SIZE, (15, 15, 15)).save(path)
    return path

FALLBACK_PATH = get_fallback()

def fetch_image(query):
    try:
        r = requests.get("https://api.pexels.com/v1/search", headers=PEXELS_HEADERS,
                         params={"query": query, "per_page": 1, "orientation": "portrait"}, timeout=10)
        if r.status_code == 200 and r.json().get("photos"):
            return requests.get(r.json()["photos"][0]["src"]["large2x"]).content
    except: pass
    
    try:
        r = requests.get("https://pixabay.com/api/", params={"key": PIXABAY_KEY, "q": query, "orientation": "vertical", "per_page": 3})
        if r.status_code == 200 and r.json().get("hits"):
            return requests.get(r.json()["hits"][0]["largeImageURL"]).content
    except: pass

    return open(FALLBACK_PATH, "rb").read()

async def generate_voice(text, out):
    pause_tag = '<break time="650ms"/>'
    processed = text.replace(".", ". " + pause_tag)
    ssml = "<speak><prosody rate='+18%' pitch='-4Hz'>" + processed + "</prosody></speak>"
    
    communicate = edge_tts.Communicate(ssml, voice="en-US-GuyNeural")
    await communicate.save(out)

def loop_audio_to_duration(audio, target_duration):
    if audio.duration >= target_duration: return audio.subclip(0, target_duration)
    n_loops = int(np.ceil(target_duration / audio.duration))
    return concatenate_audioclips([audio] * n_loops).subclip(0, target_duration)

# ======================================================
# CINEMATIC PROCESSING
# ======================================================
def cinematic_image(raw_data):
    temp_raw = os.path.join(BASE_DIR, "raw.png")
    with open(temp_raw, "wb") as f: f.write(raw_data)
    img = Image.open(temp_raw).convert("RGB")
    
    w, h = img.size
    target = 1080/1920
    if w/h > target:
        nw = int(h * target); img = img.crop(((w-nw)//2,0,(w+nw)//2,h))
    else:
        nh = int(w / target); img = img.crop((0,(h-nh)//2,w,(h+nh)//2))
    
    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.4)
    img = ImageEnhance.Color(img).enhance(0.7)

    vignette = Image.new("L", VIDEO_SIZE, 255)
    draw = ImageDraw.Draw(vignette)
    draw.ellipse([-500,-700, 1580, 2620], fill=0)
    vignette = vignette.filter(ImageFilter.GaussianBlur(300))
    img.paste((0,0,0), (0,0), vignette)
    
    proc_path = os.path.join(BASE_DIR, "processed.png")
    img.save(proc_path)
    return proc_path

def subtitle_clip(text, duration):
    words = text.split()
    def make_frame(t):
        # RGB only for MoviePy 1.0.3 stability
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0)) 
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 95)
        except: font = ImageFont.load_default()

        idx = min(int(t/duration * len(words)), len(words)-1)
        word = words[idx].upper()
        
        color = (255,255,255)
        if word.lower() in KEYWORDS["red"]: color = (255,60,60)
        elif word.lower() in KEYWORDS["yellow"]: color = (255,230,50)

        bbox = draw.textbbox((0,0), word, font=font)
        w, h = bbox[2]-bbox[0], bbox[3]-bbox[1]
        pos = ((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]//2)
        
        # Text Shadow
        draw.text((pos[0]+5, pos[1]+5), word, font=font, fill=(20,20,20))
        draw.text(pos, word, font=font, fill=color)
        return np.array(img)

    return VideoClip(make_frame, duration=duration)

# ======================================================
# MAIN PIPELINE
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    
    # Retention-Focused Topic Prompt
    topic_res = client.models.generate_content(
        model="gemini-2.0-flash", 
        contents="Give ONE viral, scary mystery topic about " + random.choice(TOPICS) + ". Max 5 words."
    )
    topic = topic_res.text.strip()

    # Retention-Focused Script Prompt (3s Hook)
    script_prompt = (
        "Write a 45s thriller script about: " + topic + ". "
        "CRITICAL: The first 3 seconds must be a 'pattern interrupt' shocking statement. "
        "Use short, fast-paced sentences. JSON format."
    )
    
    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=script_prompt,
        config={"response_mime_type":"application/json","response_schema":GENAI_SCHEMA}
    )
    data = json.loads(res.text)
    
    clips = []
    for i, scene in enumerate(data["scenes"]):
        audio_file = os.path.join(BASE_DIR, f"v_{i}.mp3")
        await generate_voice(scene["text"], audio_file)
        audio = AudioFileClip(audio_file)

        raw = fetch_image(scene['search_queries'][0] + " dark cinematic mystery")
        proc = cinematic_image(raw)
        
        z1, z2 = random.uniform(1.0, 1.02), random.uniform(1.08, 1.12)
        base = ImageClip(proc).set_duration(audio.duration).resize(lambda t: z1 + (z2-z1)*(t/audio.duration))
        
        subs = subtitle_clip(scene["text"], audio.duration)
        
        # METHOD: Lighten ensures black background of 'subs' is transparent
        clip = CompositeVideoClip([base, subs.set_overlay_method("lighten")]).set_audio(audio)
        clips.append(clip)

    if not clips:
        raise RuntimeError("❌ No scenes rendered")

    final_video = concatenate_videoclips(clips, method="compose")

    # Audio Mastering
    audio_layers = [final_video.audio]
    for track_name, vol in [("background.mp3", 0.08), ("dark_drone.mp3", 0.15)]:
        track_path = os.path.join(BASE_DIR, track_name)
        if os.path.exists(track_path):
            audio_layers.append(loop_audio_to_duration(AudioFileClip(track_path).volumex(vol), final_video.duration))

    final_video = final_video.set_audio(CompositeAudioClip(audio_layers))
    
    out_path = os.path.join(BASE_DIR, "shorts_final.mp4")
    final_video.write_videofile(out_path, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")

    # UPLOAD SECTION
    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    youtube = build("youtube", "v3", credentials=creds)
    
    youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": "🚨 " + data['title'].upper(),
                "description": data['description'] + "\n\n#Shorts #shorts #mystery #creepy",
                "categoryId": "28"
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        },
        media_body=MediaFileUpload(out_path, resumable=True)
    ).execute()
    
    print("🚀 Video Rendered AND Uploaded Successfully!")

if __name__ == "__main__":
    asyncio.run(run())
