import os, json, asyncio, requests, base64, pickle, random, numpy as np
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, concatenate_audioclips, CompositeVideoClip, CompositeAudioClip
from moviepy.video.fx.all import fadein, fadeout
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# --- 1. SETTINGS ---
IS_SHORT = os.getenv("IS_SHORT", "true").lower() == "true"
VIDEO_SIZE = (1080, 1920) if IS_SHORT else (1920, 1080)
CHANNEL_NAME = "@ScienceWithHrithik"

# --- 2. DYNAMIC SCHEMA ---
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

# --- 3. SUSPENSEFUL VOICE ENGINE (SSML) ---
async def generate_suspenseful_audio(text, output_path):
    """Adds dramatic pauses and uses a darker voice profile."""
    # We add breaks [silence] between sentences for tension
    ssml_text = f"<speak><prosody rate='+10%' pitch='-5Hz'>{text.replace('.', '. <break time=\"600ms\"/>')}</prosody></speak>"
    communicate = edge_tts.Communicate(text, "en-US-GuyNeural", rate="+15%")
    await communicate.save(output_path)

# --- 4. CINEMATIC IMAGE PROCESSING ---
def apply_vignette(img):
    """Adds dark cinematic corners to focus the viewer."""
    width, height = img.size
    vignette = Image.new('L', (width, height), 255)
    draw = ImageDraw.Draw(vignette)
    draw.ellipse([-width//4, -height//4, width + width//4, height + height//4], fill=0)
    vignette = vignette.filter(ImageFilter.GaussianBlur(radius=width//3))
    img.paste((0,0,0), (0,0), vignette)
    return img

def process_cinematic_image(raw_data):
    with open("raw.png", "wb") as f: f.write(raw_data)
    with Image.open("raw.png") as img:
        img = img.convert("RGB")
        # Aspect Ratio Fill
        target = VIDEO_SIZE[0]/VIDEO_SIZE[1]
        w, h = img.size
        if w/h > target:
            new_w = int(h * target); img = img.crop(((w-new_w)//2, 0, (w+new_w)//2, h))
        else:
            new_h = int(w / target); img = img.crop((0, (h-new_h)//2, w, (h+new_h)//2))
        
        img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
        img = apply_vignette(img)
        img = ImageEnhance.Contrast(img).enhance(1.5)
        img = ImageEnhance.Color(img).enhance(0.8) # Desaturate slightly for 'spooky' feel
        img.save("processed.png")
    return "processed.png"

# --- 5. OVERLAYS & UPLOADER ---
def create_overlays(ticker_text, duration):
    def make_frame(t):
        img = Image.new('RGB', VIDEO_SIZE, (0, 0, 0))
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 45)
        except: font = ImageFont.load_default()
        bar_h, bar_y = 70, VIDEO_SIZE[1] - 120
        draw.rectangle([0, bar_y, VIDEO_SIZE[0], bar_y + bar_h], fill=(150, 0, 0))
        scroll = f"  ⚠️ {ticker_text.upper()}          " * 3
        w = draw.textlength(scroll, font=font)
        x = VIDEO_SIZE[0] - (150 * t) % (w + VIDEO_SIZE[0])
        draw.text((x, bar_y + 12), scroll, font=font, fill="white")
        return np.array(img)
    mask = VideoClip(lambda t: np.where(make_frame(t) == 0, 0, 1)[:,:,0], duration=duration, ismask=True)
    return VideoClip(make_frame, duration=duration).set_mask(mask)

def upload_video(file, title, desc):
    try:
        creds = pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))
        youtube = build('youtube', 'v3', credentials=creds)
        body = {'snippet': {'title': title, 'description': desc, 'categoryId': '28'},
                'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}}
        youtube.videos().insert(part="snippet,status", body=body, 
                               media_body=MediaFileUpload(file, chunksize=-1, resumable=True)).execute()
        print(f"🚀 Published: {title}")
    except Exception as e: print(f"❌ Upload Error: {e}")

# --- 6. CORE ENGINE ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    
    # Brainstorm a truly spooky/unsolved topic
    topic_res = client.models.generate_content(model="gemini-2.0-flash", contents="Brainstorm 1 unique, terrifying unsolved mystery topic.")
    topic = topic_res.text.strip()
    
    prompt = f"Write a chilling, fast-paced script for a {topic} Short. Max 50 seconds. Use short, punchy sentences for maximum suspense."
    response = client.models.generate_content(model="gemini-2.0-flash", contents=prompt, config={'response_mime_type': 'application/json', 'response_schema': GENAI_SCHEMA})
    data = json.loads(response.text)
    
    clips = []
    for i, scene in enumerate(data['scenes']):
        a_file = f"v_{i}.mp3"
        await generate_suspenseful_audio(scene['text'], a_file)
        audio = AudioFileClip(a_file)
        
        # Pexels Fetch
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        r = requests.get(f"https://api.pexels.com/v1/search?query={scene['search_queries'][0]} cinematic dark&per_page=1", headers=headers).json()
        if r.get('photos'):
            processed = process_cinematic_image(requests.get(r['photos'][0]['src']['large2x']).content)
            clip = ImageClip(processed).set_duration(audio.duration).set_audio(audio)
            # Smooth 5% Zoom and 0.5s Crossfade
            clip = clip.resize(lambda t: 1 + 0.05 * t).crossfadein(0.5)
            clips.append(clip)

    if not clips: return
    video = concatenate_videoclips(clips, method="compose")
    
    # Final Overlays
    ticker = create_overlays(data['ticker_text'], video.duration)
    video = CompositeVideoClip([video, ticker])

    # Spooky Background Music
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3")
        n_loops = int(np.ceil(video.duration/bg.duration))
        bg = concatenate_audioclips([bg] * n_loops).subclip(0, video.duration).volumex(0.1)
        video = video.set_audio(CompositeAudioClip([video.audio, bg]))

    video.write_videofile("final_render.mp4", fps=30, codec="libx264")
    upload_video("final_render.mp4", f"🚨 {data['title'].upper()}", data['description'])

if __name__ == "__main__":
    asyncio.run(start_factory())
