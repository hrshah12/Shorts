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

# --- 3. SUSPENSEFUL VOICE ENGINE ---
async def generate_suspenseful_audio(text, output_path):
    """Generates high-tension narration with dramatic pauses."""
    # We use GuyNeural for that deep, cinematic documentary feel
    communicate = edge_tts.Communicate(text, "en-US-GuyNeural", rate="+18%", pitch="-5Hz")
    await communicate.save(output_path)

# --- 4. CINEMATIC IMAGE PROCESSING ---
def apply_vignette(img):
    """Adds a dark fade to the edges to increase mystery."""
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
        img = ImageEnhance.Contrast(img).enhance(1.5)
        img = ImageEnhance.Color(img).enhance(0.75) # Muted colors for spookiness
        img.save("processed.png")
    return "processed.png"

# --- 5. OVERLAYS & YOUTUBE UPLOADER ---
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
        x = VIDEO_SIZE[0] - (170 * t) % (w + VIDEO_SIZE[0])
        draw.text((x, bar_y + 15), scroll, font=font, fill="white")
        return np.array(img)
    mask = VideoClip(lambda t: np.where(make_frame(t) == 0, 0, 1)[:,:,0], duration=duration, ismask=True)
    return VideoClip(make_frame, duration=duration).set_mask(mask)

def upload_video(file, title, desc):
    """Full YouTube upload implementation."""
    try:
        creds = pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))
        youtube = build('youtube', 'v3', credentials=creds)
        body = {
            'snippet': {'title': title, 'description': desc, 'categoryId': '28'},
            'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}
        }
        youtube.videos().insert(
            part="snippet,status", 
            body=body, 
            media_body=MediaFileUpload(file, chunksize=-1, resumable=True)
        ).execute()
        print(f"🚀 Published successfully: {title}")
    except Exception as e:
        print(f"❌ Upload Error: {e}")

# --- 6. CORE PRODUCTION ENGINE ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    
    # Randomly select a viral mystery niche
    niche = random.choice(["Forbidden History", "Terrifying Space Facts", "Deep Sea Anomalies", "Unsolved Crimes"])
    topic_res = client.models.generate_content(model="gemini-2.0-flash", contents=f"Brainstorm one specific, terrifying viral topic about {niche}. Just the name.")
    topic = topic_res.text.strip()
    
    print(f"🔥 Generating: {topic}")
    
    prompt = f"Write a chilling, fast-paced script for a {topic} documentary. Short punchy sentences. High suspense. Max 45 seconds."
    response = client.models.generate_content(model="gemini-2.0-flash", contents=prompt, config={'response_mime_type': 'application/json', 'response_schema': GENAI_SCHEMA})
    data = json.loads(response.text)
    
    clips = []
    for i, scene in enumerate(data['scenes']):
        a_file = f"v_{i}.mp3"
        await generate_suspenseful_audio(scene['text'], a_file)
        audio = AudioFileClip(a_file)
        
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        r = requests.get(f"https://api.pexels.com/v1/search?query={scene['search_queries'][0]} cinematic dark&per_page=1", headers=headers).json()
        
        if r.get('photos'):
            processed = process_cinematic_image(requests.get(r['photos'][0]['src']['large2x']).content)
            clip = ImageClip(processed).set_duration(audio.duration).set_audio(audio)
            # Apply Ken Burns Zoom & Crossfade
            clip = clip.resize(lambda t: 1 + 0.05 * t).crossfadein(0.5)
            clips.append(clip)

    if not clips: return
    video = concatenate_videoclips(clips, method="compose")
    
    # Overlays
    ticker = create_overlays(data['ticker_text'], video.duration)
    video = CompositeVideoClip([video, ticker])

    # Audio Layering
    audio_layers = [video.audio]
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3")
        n_loops = int(np.ceil(video.duration/bg.duration))
        bg_final = concatenate_audioclips([bg] * n_loops).subclip(0, video.duration).volumex(0.12)
        audio_layers.append(bg_final)

    video = video.set_audio(CompositeAudioClip(audio_layers))
    
    output_file = "master_render.mp4"
    video.write_videofile(output_file, fps=30, codec="libx264", audio_codec="aac")
    
    # UPLOAD CALL
    upload_video(output_file, f"🚨 {data['title'].upper()}", data['description'])

if __name__ == "__main__":
    asyncio.run(start_factory())
