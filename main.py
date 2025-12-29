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

# --- 2. ELITE SCHEMA (With Keyword Refiner) ---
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
                    "search_queries": {
                        "type": "ARRAY", 
                        "items": {"type": "STRING"} # List of 3 backup search terms
                    }
                },
                "required": ["text", "search_queries"]
            }
        }
    },
    "required": ["title", "description", "ticker_text", "scenes"]
}

# --- 3. ASSET FETCHING WITH BACKUPS ---
def fetch_best_asset(queries):
    """Tries multiple keywords until a high-quality asset is found."""
    headers = {"Authorization": os.getenv("PEXELS_KEY")}
    for query in queries:
        try:
            # Adding 'cinematic' to every query for better results
            url = f"https://api.pexels.com/v1/search?query={query} cinematic&per_page=1"
            r = requests.get(url, headers=headers).json()
            if r.get('photos'):
                img_url = r['photos'][0]['src']['large2x']
                with open("raw.png", "wb") as f: f.write(requests.get(img_url).content)
                return "raw.png"
        except Exception as e:
            print(f"Query '{query}' failed: {e}")
            continue
    return None

# --- 4. THE TICKER ENGINE (Fixed Channel Error) ---
def create_ticker_overlay(text, duration):
    def make_frame(t):
        img = Image.new('RGB', VIDEO_SIZE, (0, 0, 0))
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 45)
        except: font = ImageFont.load_default()
        
        bar_h, bar_y = 70, VIDEO_SIZE[1] - 120
        draw.rectangle([0, bar_y, VIDEO_SIZE[0], bar_y + bar_h], fill=(180, 0, 0))
        
        scroll_text = f"  🔥 BREAKING: {text}          " * 3
        w = draw.textlength(scroll_text, font=font)
        x_pos = VIDEO_SIZE[0] - (180 * t) % (w + VIDEO_SIZE[0])
        draw.text((x_pos, bar_y + 12), scroll_text, font=font, fill="white")
        return np.array(img)

    mask_clip = VideoClip(lambda t: np.where(make_frame(t) == 0, 0, 1)[:,:,0], duration=duration, ismask=True)
    return VideoClip(make_frame, duration=duration).set_mask(mask_clip)

# --- 5. IMAGE ENHANCEMENT ---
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

# --- 6. PRODUCTION FACTORY ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    
    # Prompting for high-impact storytelling
    prompt = """
    Create a viral documentary script. 
    Topic: A terrifying or mysterious scientific/historical discovery.
    For 'search_queries', provide 3 specific cinematic keywords (e.g. ['nebula telescope deep space', 'ancient ruins jungle mist']).
    """
    
    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=prompt,
        config={'response_mime_type': 'application/json', 'response_schema': GENAI_SCHEMA}
    )
    
    data = json.loads(response.text)
    final_clips = []
    
    for i, scene in enumerate(data['scenes']):
        a_file = f"v_{i}.mp3"
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+15%").save(a_file)
        audio = AudioFileClip(a_file)
        
        # Use the Keyword Refiner
        img_raw = fetch_best_asset(scene['search_queries'])
        if img_raw:
            processed = process_image(img_raw)
            # Safe resize animation to prevent 'Broadcast' errors
            clip = ImageClip(processed).set_duration(audio.duration).set_audio(audio)
            clip = clip.resize(lambda t: 1 + 0.03 * t) 
            final_clips.append(clip)

    if not final_clips: return
    video = concatenate_videoclips(final_clips, method="compose")
    
    # Overlay Ticker
    ticker = create_ticker_overlay(data['ticker_text'], video.duration)
    video = CompositeVideoClip([video, ticker])

    # Audio Loop Fix
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3")
        if bg.duration < video.duration:
            bg = concatenate_audioclips([bg] * int(np.ceil(video.duration/bg.duration)))
        video = video.set_audio(CompositeAudioClip([video.audio, bg.subclip(0, video.duration).volumex(0.12)]))

    video.write_videofile("output.mp4", fps=24, codec="libx264", audio_codec="aac")
    print(f"✅ Created: {data['title']}")

if __name__ == "__main__":
    asyncio.run(start_factory())
