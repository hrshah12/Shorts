import os, json, asyncio, random, base64, pickle, requests, numpy as np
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
# GLOBAL SETTINGS (SHORTS ONLY)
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
    "red": {"alien","unknown","forbidden","never","impossible","warning","death"},
    "yellow": {"planet","engine","brain","signal","structure","ancient"}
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
# FALLBACK IMAGE (SELF-HEALING)
# ======================================================
def generate_placeholder():
    path = os.path.join(BASE_DIR, "auto_fallback.jpg")
    img = Image.new("RGB", VIDEO_SIZE, (12, 12, 12))
    img.save(path)
    return path

FALLBACK_IMAGE = generate_placeholder()

# ======================================================
# IMAGE FETCH (PEXELS → PIXABAY → FALLBACK)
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
            return requests.get(r.json()["photos"][0]["src"]["large2x"]).content
    except:
        pass

    try:
        r = requests.get(
            "http
