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
BITRATE = "12M"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ======================================================
# ENVIRONMENT VARIABLES
# ======================================================
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

if not GEMINI_KEY:
    raise RuntimeError("❌ GEMINI_KEY missing")
if not TOKEN_JSON:
    raise RuntimeError("❌ TOKEN_JSON missing")

PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

# ======================================================
# CONTENT DOMAINS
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
    "red": {"alien","unknown","forbidden","never","impossible","warning","death","void"},
    "yellow": {"planet","engine","brain","signal","structure","ancient","discovery"}
}

# ======================================================
# GEMINI RESPONSE SCHEMA
# ======================================================
GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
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
    "required": ["title","description","scenes"]
}

# ======================================================
# FALLBACK IMAGE
# ======================================================
def generate_placeholder():
    path = os.path.join(BASE_DIR, "auto_fallback.jpg")
    Image.new("RGB", VIDEO_SIZE, (12, 12, 12)).save(path)
    return path

FALLBACK_IMAGE = generate_placeholder()

# ======================================================
# IMAGE FETCH
# ======================================================
def fetch_image(query):
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 1, "orientation": "portrait"},
            timeout=10
        )
        if r.status_code == 200 and r.json().get("photos"):
            return requests.get(
                r.json()["photos"][0]["src"]["large2x"], timeout=10
            ).content
    except:
        pass

    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY_KEY,
                "q": query,
                "image_type": "photo",
                "orientation": "vertical",
                "per_page": 3
            },
            timeout=10
        )
        if r.status_code == 200 and r.json().get("hits"):
            return requests.get(
                r.json()["hits"][0]["largeImageURL"], timeout=10
            ).content
    except:
        pass

    return open(FALLBACK_IMAGE, "rb").read()

# ======================================================
# AUDIO LOOPING
# ======================================================
def loop_audio_to_duration(audio, target_duration):
    if audio.duration >= target_duration:
        return audio.subclip(0, target_duration)
    loops = int(np.ceil(target_duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, target_duration)

# ======================================================
# SSML VOICE
# ======================================================
async def generate_voice(text, out):
    break_tag = '<break time="650ms"/>'
    processed = text.replace(".", ". " + break_tag)

    ssml = (
        "<speak>"
        "<prosody rate='+16%' pitch='-4Hz'>"
        + processed +
        "</prosody>"
        "</speak>"
    )

    communicate = edge_tts.Communicate(
        ssml,
        voice="en-US-GuyNeural"
    )
    await communicate.save(out)

# ======================================================
# IMAGE PROCESSING
# ======================================================
def cinematic_image(raw):
    with open("raw.png", "wb") as f:
        f.write(raw)
    img = Image.open("raw.png").convert("RGB")

    w, h = img.size
    target = VIDEO_SIZE[0] / VIDEO_SIZE[1]

    if w / h > target:
        nw = int(h * target)
        img = img.crop(((w-nw)//2, 0, (w+nw)//2, h))
    else:
        nh = int(w / target)
        img = img.crop((0, (h-nh)//2, w, (h+nh)//2))

    img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(1.45)
    img = ImageEnhance.Color(img).enhance(0.7)

    vignette = Image.new("L", VIDEO_SIZE, 255)
    d = ImageDraw.Draw(vignette)
    d.ellipse([-450, -650, 1480, 2520], fill=0)
    vignette = vignette.filter(ImageFilter.GaussianBlur(280))
    img.paste((0,0,0), (0,0), vignette)

    img.save("processed.png")
    return "processed.png"

# ======================================================
# SUBTITLES (RGB SAFE)
# ======================================================
def subtitle_clip(text, duration):
    words = text.split()

    def make_frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0, 0, 0))
        draw = ImageDraw.Draw(img)

        try:
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 85
            )
        except:
            font = ImageFont.load_default()

        idx = min(int(t / duration * len(words)), len(words) - 1)
        word = words[idx].upper()
        lw = word.lower()

        color = (255,255,255)
        if lw in KEYWORDS["red"]:
            color = (255,65,65)
        elif lw in KEYWORDS["yellow"]:
            color = (255,225,50)

        bbox = draw.textbbox((0,0), word, font=font)
        w = bbox[2] - bbox[0]
        pos = ((VIDEO_SIZE[0]-w)//2, VIDEO_SIZE[1]//2)

        draw.text((pos[0]+6, pos[1]+6), word, font=font, fill=(0,0,0))
        draw.text(pos, word, font=font, fill=color)

        return np.array(img)

    return VideoClip(make_frame, duration=duration)

# ======================================================
# YOUTUBE UPLOAD
# ======================================================
def upload_to_youtube(video_path, title, description):
    creds = pickle.loads(base64.b64decode(TOKEN_JSON))
    youtube = build("youtube", "v3", credentials=creds)

    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": title[:100],
                "description": description,
                "categoryId": "28"
            },
            "status": {
                "privacyStatus": "public",
                "selfDeclaredMadeForKids": False
            }
        },
        media_body=MediaFileUpload(video_path, resumable=True)
    )

    request.execute()

# ======================================================
# MAIN PIPELINE
# ======================================================
async def run():
    client = genai.Client(api_key=GEMINI_KEY)

    topic = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Give ONE viral mystery topic about {random.choice(TOPICS)}"
    ).text.strip()

    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Write a 50s thriller script about {topic}. Start mid-danger.",
        config={"response_mime_type":"application/json","response_schema":GENAI_SCHEMA}
    )
    data = json.loads(res.text)

    clips = []

    for i, scene in enumerate(data["scenes"]):
        audio_file = f"scene_{i}.mp3"
        await generate_voice(scene["text"], audio_file)
        audio = AudioFileClip(audio_file)

        raw = fetch_image(scene["search_queries"][0] + " dark cinematic eerie")
        processed = cinematic_image(raw)

        z1, z2 = random.uniform(1,1.02), random.uniform(1.06,1.10)
        base = ImageClip(processed).set_duration(audio.duration)
        base = base.resize(lambda t: z1 + (z2-z1)*(t/audio.duration))

        subs = subtitle_clip(scene["text"], audio.duration)
        clip = CompositeVideoClip([base, subs]).set_audio(audio).crossfadein(0.4)
        clips.append(clip)

    if not clips:
        raise RuntimeError("❌ No scenes rendered")

    video = concatenate_videoclips(clips, method="compose")

    layers = [video.audio]
    for track, vol in [("background.mp3",0.08), ("dark_drone.mp3",0.18)]:
        if os.path.exists(track):
            layers.append(loop_audio_to_duration(
                AudioFileClip(track).volumex(vol), video.duration))

    video = video.set_audio(CompositeAudioClip(layers))

    out = "shorts_final.mp4"
    video.write_videofile(
        out,
        fps=FPS,
        bitrate=BITRATE,
        codec="libx264",
        audio_codec="aac"
    )

    upload_to_youtube(
        out,
        f"🚨 {data['title'].upper()}",
        data["description"] + "\n\n#shorts #science #space #mystery"
    )

    print("🚀 Video rendered AND uploaded successfully")

# ======================================================
# ENTRY
# ======================================================
if __name__ == "__main__":
    asyncio.run(run())
