import os, json, asyncio, random, base64, pickle, requests, time, numpy as np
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
BITRATE = "12M"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")

if not GEMINI_KEY:
    raise RuntimeError("❌ GEMINI_KEY missing")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

TOPICS = [
    "deep space mysteries", "alien civilizations", "hidden human history",
    "how the human body works", "engineering marvels humans built",
    "how animals survive daily life"
]

KEYWORDS = {
    "red": {"alien","unknown","forbidden","never","impossible","warning","death","blood","kill"},
    "yellow": {"planet","engine","brain","signal","structure","survive","discovery","gold","ancient"}
}

GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "ticker_text": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "minItems": 6, "maxItems": 8,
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
    "required": ["title","description","ticker_text","scenes"]
}

# ======================================================
# ASSET HELPERS
# ======================================================
def generate_placeholder():
    path = os.path.join(BASE_DIR, "auto_fallback.jpg")
    img = Image.new("RGB", VIDEO_SIZE, (15, 15, 15))
    img.save(path)
    return path

FALLBACK_IMAGE = generate_placeholder()

def fetch_image(query):
    try:
        r = requests.get("https://api.pexels.com/v1/search", headers=PEXELS_HEADERS,
                         params={"query": query, "per_page": 1, "orientation": "portrait"}, timeout=10)
        if r.status_code == 200 and r.json().get("photos"):
            return requests.get(r.json()["photos"][0]["src"]["large2x"]).content
    except: pass

    try:
        r = requests.get("https://pixabay.com/api/", params={"key": PIXABAY_KEY, "q": query,
                         "image_type": "photo", "orientation": "vertical", "per_page": 3}, timeout=10)
        if r.status_code == 200 and r.json().get("hits"):
            return requests.get(r.json()["hits"][0]["largeImageURL"]).content
    except: pass

    return open(FALLBACK_IMAGE, 'rb').read()

def loop_audio_to_duration(audio, target_duration):
    if audio.duration >= target_duration: return audio.subclip(0, target_duration)
    n_loops = int(np.ceil(target_duration / audio.duration))
    return concatenate_audioclips([audio] * n_loops).subclip(0, target_duration)

async def generate_voice(text, out):
    # FIXED: Backslash logic moved outside the f-string to avoid SyntaxError
    pause_tag = '<break time="700ms"/>'
    processed_text = text.replace('.', f'. {pause_tag}')
    ssml = f"<speak><prosody rate='+15%' pitch='-5Hz'>{processed_text}</prosody></speak>"
    
    communicate = edge_tts.Communicate(text, "en-US-GuyNeural", rate="+18%")
    await communicate.save(out)

# ======================================================
# VIDEO PROCESSING
# ======================================================
def cinematic_image(raw_data):
    with open("raw.png", "wb") as f: f.write(raw_data)
    img = Image.open("raw.png").convert("RGB")
    
    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]
    if w/h > target:
        nw = int(h * target); img = img.crop(((w-nw)//2,0,(w+nw)//2,h))
    else:
        nh = int(w / target); img = img.crop((0,(h-nh)//2,w,(h+nh)//2))
    
    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.4)
    img = ImageEnhance.Color(img).enhance(0.7)

    vignette = Image.new("L", VIDEO_SIZE, 255)
    draw = ImageDraw.Draw(vignette)
    draw.ellipse([-400,-600, VIDEO_SIZE[0]+400, VIDEO_SIZE[1]+600], fill=0)
    vignette = vignette.filter(ImageFilter.GaussianBlur(250))
    img.paste((0,0,0), (0,0), vignette)
    
    img.save("processed.png")
    return "processed.png"

def subtitle_clip(text, duration):
    words = text.split()
    def make_frame(t):
        # Using RGBA for the subtitle layer
        img = Image.new("RGBA", VIDEO_SIZE, (0,0,0,0))
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 80)
        except: font = ImageFont.load_default()

        idx = min(int(t/duration * len(words)), len(words)-1)
        word = words[idx].upper()
        
        color = (255,255,255,255)
        if word.lower() in KEYWORDS["red"]: color = (255,50,50,255)
        elif word.lower() in KEYWORDS["yellow"]: color = (255,220,0,255)

        bbox = draw.textbbox((0,0), word, font=font)
        w, h = bbox[2]-bbox[0], bbox[3]-bbox[1]
        pos = ((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]//2)
        
        # Shadow for pop
        draw.text((pos[0]+5, pos[1]+5), word, font=font, fill=(0,0,0,150))
        draw.text(pos, word, font=font, fill=color)
        return np.array(img)

    return VideoClip(make_frame, duration=duration).set_ismask(False)

# ======================================================
# MAIN ENGINE
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    domain = random.choice(TOPICS)
    
    topic_call = client.models.generate_content(model="gemini-2.0-flash", 
                 contents=f"Generate a terrifying, viral mystery topic for {domain}. Name only.")
    topic = topic_call.text.strip()

    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Write a 50sec viral thriller script about: {topic}. Start mid-danger. Use punchy sentences.",
        config={"response_mime_type":"application/json","response_schema":GENAI_SCHEMA}
    )
    data = json.loads(res.text)
    
    clips = []
    for i, scene in enumerate(data["scenes"]):
        audio_file = f"v_{i}.mp3"
        await generate_voice(scene["text"], audio_file)
        audio = AudioFileClip(audio_file)

        raw = fetch_image(scene['search_queries'][0] + " dark cinematic mystery")
        proc = cinematic_image(raw)
        
        z1, z2 = random.uniform(1, 1.02), random.uniform(1.05, 1.09)
        # FIXED: convert_rgb() ensures background is compatible with alpha subtitles
        base = ImageClip(proc).set_duration(audio.duration).resize(lambda t: z1 + (z2-z1)*(t/audio.duration)).convert_rgb()
        
        subs = subtitle_clip(scene["text"], audio.duration)
        
        # Crossfade added for pro transition
        scene_clip = CompositeVideoClip([base, subs]).set_audio(audio).crossfadein(0.4)
        clips.append(scene_clip)

    final_video = concatenate_videoclips(clips, method="compose")

    # Audio Mastering
    audio_layers = [final_video.audio]
    for bg_file, vol in [("background.mp3", 0.08), ("dark_drone.mp3", 0.15)]:
        if os.path.exists(bg_file):
            audio_layers.append(loop_audio_to_duration(AudioFileClip(bg_file).volumex(vol), final_video.duration))
    
    if os.path.exists("heartbeat.mp3"):
        hb = loop_audio_to_duration(AudioFileClip("heartbeat.mp3").volumex(0.25), final_video.duration*0.3).set_start(final_video.duration*0.7)
        audio_layers.append(hb)

    final_video = final_video.set_audio(CompositeAudioClip(audio_layers))
    
    output_path = "master_output.mp4"
    final_video.write_videofile(output_path, fps=FPS, bitrate=BITRATE, codec="libx264", audio_codec="aac")
    
    print(f"🚀 Video Produced: {data['title']}")
    # upload_video(output_path, f"🚨 {data['title'].upper()}", data['description'])

if __name__ == "__main__":
    asyncio.run(run())
