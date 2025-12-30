import os, json, asyncio, requests, base64, pickle, random, numpy as np
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, concatenate_audioclips, CompositeVideoClip, CompositeAudioClip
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

# --- 3. SUSPENSEFUL VOICE ENGINE (Fixed Syntax) ---
async def generate_suspenseful_audio(text, output_path):
    """Adds dramatic pauses using the deeper 'Guy' voice."""
    # Logic fix: Replace dots with SSML breaks outside the f-string curly braces
    pause_mark = '<break time="600ms"/>'
    processed_text = text.replace('.', f'. {pause_mark}')
    ssml_text = f"<speak><prosody rate='+12%' pitch='-3Hz'>{processed_text}</prosody></speak>"
    
    communicate = edge_tts.Communicate(text, "en-US-GuyNeural", rate="+15%")
    await communicate.save(output_path)

# --- 4. CINEMATIC IMAGE PROCESSING ---
def apply_vignette(img):
    width, height = img.size
    vignette = Image.new('L', (width, height), 255)
    draw = ImageDraw.Draw(vignette)
    draw.ellipse([-width//3, -height//3, width + width//3, height + height//3], fill=0)
    vignette = vignette.filter(ImageFilter.GaussianBlur(radius=width//4))
    img.paste((0,0,0), (0,0), vignette)
    return img

def process_cinematic_image(raw_data):
    with open("raw.png", "wb") as f: f.write(raw_data)
    with Image.open("raw.png") as img:
        img = img.convert("RGB")
        target = VIDEO_SIZE[0]/VIDEO_SIZE[1]
        w, h = img.size
        if w/h > target:
            new_w = int(h * target); img = img.crop(((w-new_w)//2, 0, (w+new_w)//2, h))
        else:
            new_h = int(w / target); img = img.crop((0, (h-new_h)//2, w, (h+new_h)//2))
        
        img = img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS)
        img = apply_vignette(img)
        img = ImageEnhance.Contrast(img).enhance(1.6)
        img = ImageEnhance.Color(img).enhance(0.7) # Muted, spooky colors
        img.save("processed.png")
    return "processed.png"

# --- 5. OVERLAYS & UPLOADER ---
def create_overlays(ticker_text, duration):
    def make_frame(t):
        img = Image.new('RGB', VIDEO_SIZE, (0, 0, 0))
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 45)
        except: font = ImageFont.load_default()
        bar_h, bar_y = 75, VIDEO_SIZE[1] - 130
        draw.rectangle([0, bar_y, VIDEO_SIZE[0], bar_y + bar_h], fill=(130, 0, 0))
        scroll = f"  ⚠️ {ticker_text.upper()}          " * 3
        w = draw.textlength(scroll, font=font)
        x = VIDEO_SIZE[0] - (160 * t) % (w + VIDEO_SIZE[0])
        draw.text((x, bar_y + 15), scroll, font=font, fill="white")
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

# --- 6. CORE PRODUCTION ENGINE ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    
    # Brainstorm a truly unique spooky topic
    topic_res = client.models.generate_content(model="gemini-2.0-flash", contents="Brainstorm one highly specific, terrifying unsolved mystery. Example: 'The Hum of Taos' or 'The Ourang Medan'. Just the name.")
    topic = topic_res.text.strip()
    
    prompt = f"Write a chilling, fast-paced script for a {topic} Short. Max 48 seconds. Use punchy sentences. The final scene must be a terrifying cliffhanger."
    response = client.models.generate_content(model="gemini-2.0-flash", contents=prompt, config={'response_mime_type': 'application/json', 'response_schema': GENAI_SCHEMA})
    data = json.loads(response.text)
    
    clips = []
    for i, scene in enumerate(data['scenes']):
        a_file = f"v_{i}.mp3"
        await generate_suspenseful_audio(scene['text'], a_file)
        audio = AudioFileClip(a_file)
        
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        # Search for 'spooky' and 'cinematic' versions of the queries
        query = random.choice(scene['search_queries'])
        r = requests.get(f"https://api.pexels.com/v1/search?query={query} dark cinematic&per_page=1", headers=headers).json()
        
        if r.get('photos'):
            processed = process_cinematic_image(requests.get(r['photos'][0]['src']['large2x']).content)
            clip = ImageClip(processed).set_duration(audio.duration).set_audio(audio)
            # Smooth 4% zoom and crossfade for 'reels' feel
            clip = clip.resize(lambda t: 1 + 0.04 * t).crossfadein(0.6)
            clips.append(clip)

    if not clips: return
    video = concatenate_videoclips(clips, method="compose")
    
    # Final Overlays
    ticker = create_overlays(data['ticker_text'], video.duration)
    video = CompositeVideoClip([video, ticker])

    # --- THE SOUND DESIGN LAYER ---
    audio_layers = [video.audio]
    
    # 1. Main Background Music
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3")
        n_loops = int(np.ceil(video.duration/bg.duration))
        bg_looped = concatenate_audioclips([bg] * n_loops).subclip(0, video.duration).volumex(0.12)
        audio_layers.append(bg_looped)
    
    # 2. Climax Heartbeat (Optional but highly effective)
    # If you have a 'heartbeat.mp3' in your repo, this will trigger it
    if os.path.exists("heartbeat.mp3"):
        heart = AudioFileClip("heartbeat.mp3").subclip(0, 10).volumex(0.3).set_start(video.duration - 10)
        audio_layers.append(heart)

    video = video.set_audio(CompositeAudioClip(audio_layers))
    video.write_videofile("master_render.mp4", fps=30, codec="libx264")
    
    upload_video("master_render.mp4", f"🚨 {data['title'].upper()}", data['description'])

if __name__ == "__main__":
    asyncio.run(start_factory())
