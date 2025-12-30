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

# ======================================================
# ENVIRONMENT KEYS
# ======================================================
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")

if not GEMINI_KEY:
    raise RuntimeError("❌ GEMINI_KEY missing")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

# ======================================================
# CONTENT DOMAINS (LOCKED)
# ======================================================
TOPICS = [
    "deep space mysteries",
    "alien civilizations",
    "hidden human history",
    "how the human body works",
    "engineering marvels humans built",
    "how animals survive daily life"
]

KEYWORDS = {
    "red": {"alien","unknown","forbidden","never","impossible","warning"},
    "yellow": {"planet","engine","brain","signal","structure","survive"}
}

# ======================================================
# GEMINI SCHEMA
# ======================================================
GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "ticker_text": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "minItems": 6,
            "maxItems": 8,
            "items": {
                "type": "OBJECT",
                "properties": {
                    "text": {"type": "STRING"},
                    "search_queries": {
                        "type": "ARRAY",
                        "items": {"type": "STRING"}
                    }
                },
                "required": ["text","search_queries"]
            }
        }
    },
    "required": ["title","description","ticker_text","scenes"]
}

# ======================================================
# FALLBACK IMAGE (SELF-HEALING)
# ======================================================
def generate_placeholder():
    path = os.path.join(BASE_DIR, "auto_fallback.jpg")
    img = Image.new("RGB", VIDEO_SIZE, (15, 15, 15))
    draw = ImageDraw.Draw(img)
    draw.text((VIDEO_SIZE[0]//2 - 220, VIDEO_SIZE[1]//2),
              "CONTENT LOADING", fill=(180,180,180))
    img.save(path)
    return path

def resolve_fallback_image():
    candidates = [
        os.path.join(BASE_DIR, "assets", "fallback.jpg"),
        os.path.join(os.getcwd(), "assets", "fallback.jpg"),
    ]
    for p in candidates:
        if os.path.exists(p):
            print(f"✅ Using fallback image: {p}")
            return p
    print("⚠️ No fallback image found — auto generating")
    return generate_placeholder()

FALLBACK_IMAGE = resolve_fallback_image()

# ======================================================
# IMAGE PROVIDERS
# ======================================================
def pexels_search(query):
    if not PEXELS_HEADERS:
        return None
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 1, "orientation": "portrait"},
            timeout=10
        )
        if r.status_code == 200:
            data = r.json()
            if data.get("photos"):
                return data["photos"][0]["src"]["large2x"]
    except:
        pass
    return None

def pixabay_search(query):
    if not PIXABAY_KEY:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY_KEY,
                "q": query,
                "image_type": "photo",
                "orientation": "vertical",
                "per_page": 3,
                "safesearch": "true"
            },
            timeout=10
        )
        if r.status_code == 200:
            data = r.json()
            if data.get("hits"):
                return data["hits"][0]["largeImageURL"]
    except:
        pass
    return None

def fetch_image(query):
    url = pexels_search(query)
    if url:
        return requests.get(url, timeout=10).content

    url = pixabay_search(query)
    if url:
        return requests.get(url, timeout=10).content

    return FALLBACK_IMAGE

# ======================================================
# AUDIO SAFETY (CRITICAL FIX)
# ======================================================
def loop_audio_to_duration(audio, target_duration):
    if audio.duration >= target_duration:
        return audio.subclip(0, target_duration)

    clips = []
    t = 0.0
    while t < target_duration:
        clips.append(audio)
        t += audio.duration

    return concatenate_audioclips(clips).subclip(0, target_duration)

# ======================================================
# SSML VOICE
# ======================================================
async def generate_voice(text, out):
    paused = text.replace(".", '.<break time="600ms"/>')
    ssml = f"<speak>{paused}</speak>"
    voice = edge_tts.Communicate(
        ssml,
        voice="en-US-GuyNeural",
        rate="+18%",
        pitch="-6Hz"
    )
    await voice.save(out)

# ======================================================
# IMAGE PROCESSING
# ======================================================
def cinematic_image(raw):
    if isinstance(raw, str):
        img = Image.open(raw).convert("RGB")
    else:
        with open("raw.png", "wb") as f:
            f.write(raw)
        img = Image.open("raw.png").convert("RGB")

    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    if w/h > target:
        nw = int(h * target)
        img = img.crop(((w-nw)//2,0,(w+nw)//2,h))
    else:
        nh = int(w / target)
        img = img.crop((0,(h-nh)//2,w,(h+nh)//2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Brightness(img).enhance(0.95)
    img = ImageEnhance.Contrast(img).enhance(1.6)
    img = ImageEnhance.Color(img).enhance(0.65)

    vignette = Image.new("L", VIDEO_SIZE, 255)
    d = ImageDraw.Draw(vignette)
    d.ellipse([-300,-500,1380,2420], fill=0)
    vignette = vignette.filter(ImageFilter.GaussianBlur(300))
    img.paste((0,0,0),(0,0),vignette)

    img.save("processed.png")
    return "processed.png"

# ======================================================
# SUBTITLES (PILLOW 10 SAFE)
# ======================================================
def subtitle_clip(text, duration):
    words = text.split()

    def make_frame(t):
        img = Image.new("RGBA", VIDEO_SIZE, (0,0,0,0))
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 68
            )
        except:
            font = ImageFont.load_default()

        idx = min(int(t/duration * len(words)), len(words)-1)
        word = words[idx]
        lw = word.lower()

        color = (255,255,255,255)
        if lw in KEYWORDS["red"]:
            color = (255,60,60,255)
        elif lw in KEYWORDS["yellow"]:
            color = (255,200,60,255)

        bbox = draw.textbbox((0,0), word, font=font)
        w = bbox[2] - bbox[0]

        draw.text(
            ((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]//2),
            word,
            font=font,
            fill=color
        )
        return np.array(img)

    return VideoClip(make_frame, duration=duration)

# ======================================================
# YOUTUBE UPLOAD
# ======================================================
def upload_video(file, title, desc):
    creds = pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))
    yt = build("youtube","v3",credentials=creds)
    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet":{"title":title,"description":desc,"categoryId":"28"},
            "status":{"privacyStatus":"public","selfDeclaredMadeForKids":False}
        },
        media_body=MediaFileUpload(file,resumable=True)
    ).execute()

# ======================================================
# MAIN PIPELINE
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)
    domain = random.choice(TOPICS)

    topic = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Give ONE viral short topic about {domain}"
    ).text.strip()

    prompt = f"""
    Start mid-action.
    No intro.
    45–55 seconds.
    End unresolved.
    Topic: {topic}
    """

    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=prompt,
        config={"response_mime_type":"application/json","response_schema":GENAI_SCHEMA}
    )

    data = json.loads(res.text)
    clips = []

    for i, scene in enumerate(data["scenes"]):
        audio_file = f"voice_{i}.mp3"
        await generate_voice(scene["text"], audio_file)
        audio = AudioFileClip(audio_file)

        refined = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=f"Cinematic stock footage search for: {scene['search_queries'][0]}"
        ).text.strip()

        raw = fetch_image(refined + " dark cinematic dramatic")
        processed = cinematic_image(raw)

        z1, z2 = random.uniform(1,1.03), random.uniform(1.04,1.07)
        base = ImageClip(processed).set_duration(audio.duration)
        base = base.resize(lambda t: z1 + (z2-z1)*(t/audio.duration))

        subs = subtitle_clip(scene["text"], audio.duration)
        clip = CompositeVideoClip([base, subs]).set_audio(audio)
        clips.append(clip)

    video = concatenate_videoclips(clips, method="compose")

    layers = [video.audio]

    if os.path.exists("background.mp3"):
        bg = loop_audio_to_duration(AudioFileClip("background.mp3").volumex(0.08), video.duration)
        layers.append(bg)

    if os.path.exists("dark_drone.mp3"):
        drone = loop_audio_to_duration(AudioFileClip("dark_drone.mp3").volumex(0.18), video.duration)
        layers.append(drone)

    if os.path.exists("heartbeat.mp3"):
        hb = loop_audio_to_duration(
            AudioFileClip("heartbeat.mp3").volumex(0.25),
            video.duration * 0.3
        ).set_start(video.duration * 0.7)
        layers.append(hb)

    video = video.set_audio(CompositeAudioClip(layers))

    out = "shorts_final.mp4"
    video.write_videofile(
        out,
        fps=FPS,
        bitrate=BITRATE,
        codec="libx264",
        audio_codec="aac",
        threads=4,
        preset="medium"
    )

    upload_video(
        out,
        f"🚨 {data['title'].upper()}",
        data["description"] + "\n#shorts #science #space"
    )

# ======================================================
# ENTRY
# ======================================================
if __name__ == "__main__":
    asyncio.run(run())
