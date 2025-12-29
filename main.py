import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle, random
from google import genai
from typing import List
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, concatenate_audioclips, CompositeVideoClip, CompositeAudioClip
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# --- 1. SETTINGS ---
IS_SHORT = os.getenv("IS_SHORT", "true").lower() == "true"
VIDEO_SIZE = (1080, 1920) if IS_SHORT else (1920, 1080)
CHANNEL_NAME = "@YourChannel" # Change this to your handle

# --- 2. RAW SCHEMA ---
GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "ticker_text": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "text": {"type": "STRING"},
                    "search_queries": {"type": "ARRAY", "items": {"type": "STRING"}}
                },
                "required": ["text", "search_queries"]
            }
        }
    },
    "required": ["title", "description", "ticker_text", "scenes"]
}

# --- 3. WATERMARK & TICKER ENGINE ---
def create_overlays(ticker_text, duration):
    """Creates a combined overlay of the news ticker and the channel watermark."""
    def make_frame(t):
        img = Image.new('RGB', VIDEO_SIZE, (0, 0, 0))
        draw = ImageDraw.Draw(img)
        try: 
            font_ticker = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 45)
            font_watermark = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 35)
        except: 
            font_ticker = font_watermark = ImageFont.load_default()
        
        # 1. News Ticker (Bottom)
        bar_h, bar_y = 70, VIDEO_SIZE[1] - 120
        draw.rectangle([0, bar_y, VIDEO_SIZE[0], bar_y + bar_h], fill=(180, 0, 0))
        scroll_text = f"  🔥 BREAKING: {ticker_text}          " * 3
        w = draw.textlength(scroll_text, font=font_ticker)
        x_pos = VIDEO_SIZE[0] - (180 * t) % (w + VIDEO_SIZE[0])
        draw.text((x_pos, bar_y + 12), scroll_text, font=font_ticker, fill="white")
        
        # 2. Watermark (Top Right)
        draw.text((VIDEO_SIZE[0]-250, 80), CHANNEL_NAME, font=font_watermark, fill=(255, 255, 255, 128))
        
        return np.array(img)

    mask_clip = VideoClip(lambda t: np.where(make_frame(t) == 0, 0, 1)[:,:,0], duration=duration, ismask=True)
    return VideoClip(make_frame, duration=duration).set_mask(mask_clip)

# --- 4. YOUTUBE UPLOADER ---
def upload_video(file_path, title, description):
    """Authenticates and uploads to YouTube."""
    try:
        creds = pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))
        youtube = build('youtube', 'v3', credentials=creds)
        
        body = {
            'snippet': {'title': title, 'description': description, 'categoryId': '28'},
            'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}
        }
        
        insert_request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
        )
        response = insert_request.execute()
        print(f"🚀 UPLOAD SUCCESS: https://youtu.be/{response['id']}")
    except Exception as e:
        print(f"❌ UPLOAD FAILED: {e}")

# --- 5. ASSET & IMAGE HELPERS ---
def fetch_best_asset(queries):
    headers = {"Authorization": os.getenv("PEXELS_KEY")}
    for query in queries:
        try:
            url = f"https://api.pexels.com/v1/search?query={query}&per_page=1"
            r = requests.get(url, headers=headers).json()
            if r.get('photos'):
                img_url = r['photos'][0]['src']['large2x']
                with open("raw.png", "wb") as f: f.write(requests.get(img_url).content)
                return "raw.png"
        except: continue
    return None

def process_image(img_path):
    with Image.open(img_path) as img:
        img = img.convert("RGB")
        target_ratio = VIDEO_SIZE[0]/VIDEO_SIZE[1]
        w, h = img.size
        if w/h > target_ratio:
            new_w = int(h * target_ratio); img = img.crop(((w - new_w)//2, 0, (w + new_w)//2, h))
        else:
            new_h = int(w / target_ratio); img = img.crop((0, (h - new_h)//2, w, (h + new_h)//2))
        img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
        img = ImageEnhance.Contrast(img).enhance(1.3)
        img = ImageEnhance.Color(img).enhance(1.3).filter(ImageFilter.SHARPEN)
        img.save("processed.png")
    return "processed.png"

# --- 6. MAIN FACTORY ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    topic = random.choice(["Dyatlov Pass", "Bermuda Triangle", "Voynich Manuscript", "Antikythera Mechanism"])
    
    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Script for a high-tension mystery about {topic}.",
        config={'response_mime_type': 'application/json', 'response_schema': GENAI_SCHEMA}
    )
    
    data = json.loads(response.text)
    final_clips = []
    
    for i, scene in enumerate(data['scenes']):
        a_file = f"v_{i}.mp3"
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+15%").save(a_file)
        audio = AudioFileClip(a_file)
        img_raw = fetch_best_asset(scene['search_queries'])
        if img_raw:
            processed = process_image(img_raw)
            clip = ImageClip(processed).set_duration(audio.duration).set_audio(audio)
            clip = clip.resize(lambda t: 1 + 0.03 * t) 
            final_clips.append(clip)

    if not final_clips: return
    video = concatenate_videoclips(final_clips, method="compose")
    
    # Add Overlays (Ticker + Watermark)
    overlays = create_overlays(data['ticker_text'], video.duration)
    video = CompositeVideoClip([video, overlays])

    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3")
        if bg.duration < video.duration:
            bg = concatenate_audioclips([bg] * int(np.ceil(video.duration/bg.duration)))
        video = video.set_audio(CompositeAudioClip([video.audio, bg.subclip(0, video.duration).volumex(0.12)]))

    output_file = "output.mp4"
    video.write_videofile(output_file, fps=24, codec="libx264", audio_codec="aac")
    
    # THE MISSING STEP: UPLOAD
    upload_video(output_file, data['title'].upper(), data['description'])

if __name__ == "__main__":
    asyncio.run(start_factory())
