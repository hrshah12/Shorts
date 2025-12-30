import os, json, asyncio, random, base64, pickle, requests, numpy as np
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip,
    CompositeAudioClip, concatenate_audioclips
)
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

if not GEMINI_KEY:
    raise RuntimeError("❌ GEMINI_KEY missing")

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
# FALLBACK IMAGE
# ======================================================
def generate_placeholder():
    path = os.path.join(BASE_DIR, "auto_fallback.jpg")
    Image.new("RGB", VIDEO_SIZE, (15, 15, 15)).save(path)
    return path

FALLBACK_IMAGE = generate_placeholder()

# ======================================================
# IMAGE FETCH (PEXELS → PIXABAY → FALLBACK)
# ======================================================
def fetch_image(query):
    # Pexels
    try:
        r = requests.get(
            "https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query": query, "per_page": 1, "orientation": "portrait"},
            timeout=10
        )
        if r.status_code == 200 and r.json().get("photos"):
            return requests.get(r.json()["photos"][0]["src"]["large2x"], timeout=10).content
    except:
        pass

    # Pixabay (HTTPS)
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
            return requests.get(r.json()["hits"][0]["largeImageURL"], timeout=10).content
    except:
        pass

    return open(FALLBACK_IMAGE, "rb").read()

# ======================================================
# AUDIO LOOPING (ROBUST)
# ======================================================
def loop_audio_to_duration(audio, target_duration):
    if audio.duration >= target_duration:
        return audio.subclip(0, target_duration)
    loops = int(np.ceil(target_duration / audio.duration))
    return concatenate_audioclips([audio] * loops).subclip(0, target_duration)

# ======================================================
# SSML VOICE (CORRECTLY USED)
# ======================================================
async def generate_voice(text, out):
    break_tag = '<break time="650ms"/>'
    processed = text.replace(".", f". {break
