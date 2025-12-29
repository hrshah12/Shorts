import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle, random
from google import genai
from typing import List
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, concatenate_audioclips, CompositeVideoClip, CompositeAudioClip
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# --- 1. SETTINGS & TREND SCANNER ---
IS_SHORT = os.getenv("IS_SHORT", "true").lower() == "true"
VIDEO_SIZE = (1080, 1920) if IS_SHORT else (1920, 1080)

def get_trending_topic():
    # Fallback to high-retention niches if API fails
    trends = ["James Webb Telescope Discovery", "Ancient Egyptian Technology", "Deep Sea Megalodon Evidence", "Mars Colony Architecture"]
    return random.choice(trends)

GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "thumb_text": {"type": "STRING"},
        "ticker_text": {"type": "STRING"}, # News ticker content
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"text": {"type": "STRING"}, "search": {"type": "STRING"}},
                "required": ["text", "search"]
            }
        }
    },
    "required": ["title", "description", "thumb_text", "ticker_text", "scenes"]
}

# --- 2. THE TICKER ENGINE (News Overlay) ---
def create_ticker_overlay(text, duration):
    """Creates a scrolling news ticker at the bottom of the video."""
    def make_frame(t):
        img = Image.new('RGBA', VIDEO_SIZE, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 40)
        except: font = ImageFont.load_default()
        
        # Red bar background
        bar_h = 60
        bar_y = VIDEO_SIZE[1] - 100
        draw.rectangle([0, bar_y, VIDEO_SIZE[0], bar_y + bar_h], fill=(200, 0, 0, 200))
        
        # Scrolling logic
        full_text = f" BREAKING NEWS: {text}          " * 3
        w, _ = draw.textbbox((0,0), full_text, font=font)[2:]
        x_speed = 150 # pixels per second
        x_pos = VIDEO_SIZE[0] - (x_speed * t) % (w + VIDEO_SIZE[0])
        
        draw.text((x_pos, bar_y + 10), full_text, font=font, fill="white")
        return np.array(img)
    
    return VideoClip(make_frame, duration=duration).set_ismask(False)

# --- 3. AUDIO FIX: PROPER CONCATENATION ---
def get_looped_background(audio_path, target_duration):
    """Fixes the AttributeError by using concatenate_audioclips."""
    bg = AudioFileClip(audio_path)
    if bg.duration < target_duration:
        n_loops = int(np.ceil(target_duration / bg.duration))
        bg = concatenate_audioclips([bg] * n_loops)
    return bg.subclip(0, target_duration).volumex(0.1)

# --- 4. PRODUCTION & UPLOADER ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    creds = pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))
    youtube = build('youtube', 'v3', credentials=creds)
    
    trend = get_trending_topic()
    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Viral script about {trend}.",
        config={'response_mime_type': 'application/json', 'response_schema': GENAI_SCHEMA}
    )
    
    data = json.loads(response.text)
    final_clips = []
    hero_image = None
    
    for i, scene in enumerate(data['scenes']):
        a_file = f"v_{i}.mp3"
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+15%").save(a_file)
        audio = AudioFileClip(a_file)
        
        # Fetch asset
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        r = requests.get(f"https://api.pexels.com/v1/search?query={scene['search']}&per_page=1", headers=headers).json()
        img_url = r['photos'][0]['src']['original']
        img_raw = f"raw_{i}.png"
        with open(img_raw, "wb") as f: f.write(requests.get(img_url).content)
        
        if i == 0: hero_image = img_raw
        with Image.open(img_raw) as img:
            img.resize(VIDEO_SIZE).save(f"f_{i}.png")
        
        final_clips.append(ImageClip(f"f_{i}.png").set_duration(audio.duration).set_audio(audio))

    video = concatenate_videoclips(final_clips, method="compose")
    
    # Add News Ticker
    ticker = create_ticker_overlay(data['ticker_text'], video.duration)
    video = CompositeVideoClip([video, ticker])

    if os.path.exists("background.mp3"):
        bg = get_looped_background("background.mp3", video.duration)
        video = video.set_audio(CompositeAudioClip([video.audio, bg]))

    video.write_videofile("output.mp4", fps=24, codec="libx264")
    
    # Uploading
    req = youtube.videos().insert(
        part="snippet,status",
        body={'snippet': {'title': data['title'], 'description': data['description'], 'categoryId': '28'},
              'status': {'privacyStatus': 'public'}},
        media_body=MediaFileUpload("output.mp4", chunksize=-1, resumable=True)
    )
    req.execute()
    print(f"✅ Success: {data['title']}")

if __name__ == "__main__":
    asyncio.run(start_factory())
