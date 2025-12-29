import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle, random
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, CompositeVideoClip, CompositeAudioClip
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# --- 1. SETTINGS & MODE ---
IS_SHORT = os.getenv("IS_SHORT", "true").lower() == "true"
VIDEO_SIZE = (1080, 1920) if IS_SHORT else (1920, 1080)

TOPIC_POOL = [
    {"topic": "Human Body Anomalies", "keywords": "anatomy biological medical nature"},
    {"topic": "Impossible Ancient Architecture", "keywords": "ancient ruins archaeology historical megalith"},
    {"topic": "Deep Sea Mysteries", "keywords": "underwater ocean floor deep sea marine"},
    {"topic": "Future Megastructures", "keywords": "sci-fi space technology cinematic"},
    {"topic": "Alien Civilizations", "keywords": "deep space telescope cosmos mysterious"}
]

# --- 2. RAW SCHEMA (The Fix for AttributeError) ---
# We define the schema as a standard dict that Gemini understands natively.
GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "text": {"type": "STRING"},
                    "search": {"type": "STRING"}
                },
                "required": ["text", "search"]
            }
        }
    },
    "required": ["title", "description", "scenes"]
}

# --- 3. ASSET ENGINE ---
def get_viral_asset(topic_obj, query):
    try:
        search_query = f"{query} {topic_obj['keywords']} 4k cinematic"
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        r = requests.get(f"https://api.pexels.com/v1/search?query={search_query}&per_page=1", headers=headers).json()
        img_url = r['photos'][0]['src']['original']
        
        with open("raw.png", "wb") as f: f.write(requests.get(img_url).content)
        
        with Image.open("raw.png") as img:
            img = ImageEnhance.Contrast(img).enhance(1.2)
            img = ImageEnhance.Color(img).enhance(1.3)
            
            target_ratio = 9/16 if IS_SHORT else 16/9
            w, h = img.size
            if w/h > target_ratio:
                new_w = int(h * target_ratio); img = img.crop(((w - new_w)//2, 0, (w + new_w)//2, h))
            else:
                new_h = int(w / target_ratio); img = img.crop((0, (h - new_h)//2, w, (h + new_h)//2))
            
            img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save("scene.png")
        return "scene.png"
    except Exception as e:
        print(f"Pexels Error: {e}")
        return None

# --- 4. MOTION & CAPTIONS ---
def apply_motion(clip):
    def frame_processor(get_frame, t):
        img = get_frame(t)
        h, w = img.shape[:2]
        scale = 1.0 + (0.15 * (t / clip.duration)) 
        resized = cv2.resize(img, (int(w*scale), int(h*scale)), interpolation=cv2.INTER_LANCZOS4)
        sy, sx = (resized.shape[0]-h)//2, (resized.shape[1]-w)//2
        return resized[sy:sy+h, sx:sx+w]
    return clip.fl(frame_processor)

def create_captions(text, duration):
    txt_img = Image.new('RGBA', VIDEO_SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(txt_img)
    try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 90 if IS_SHORT else 65)
    except: font = ImageFont.load_default()
    
    words = text.split()
    chunks = [" ".join(words[i:i+3]) for i in range(0, len(words), 3)]
    full_text = "\n".join(chunks).upper()
    
    center_y = 1450 if IS_SHORT else 850
    draw.multiline_text((VIDEO_SIZE[0]//2 + 4, center_y + 4), full_text, font=font, fill="black", anchor="mm", align="center")
    draw.multiline_text((VIDEO_SIZE[0]//2, center_y), full_text, font=font, fill="yellow", anchor="mm", align="center")
    return ImageClip(np.array(txt_img)).set_duration(duration)

# --- 5. YOUTUBE UPLOADER & PINNER ---
def upload_and_pin(file, title, desc):
    try:
        creds = pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))
        youtube = build('youtube', 'v3', credentials=creds)
        
        upload_request = youtube.videos().insert(
            part="snippet,status",
            body={'snippet': {'title': title, 'description': desc, 'categoryId': '28'},
                  'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}},
            media_body=MediaFileUpload(file, chunksize=-1, resumable=True)
        )
        response = upload_request.execute()
        video_id = response['id']
        print(f"✅ Uploaded: {video_id}")

        comment_text = "Check out our latest deep-dive documentary on the channel! 🚀" if IS_SHORT else "Loved this? Watch the quick version here! 🔥"
        
        youtube.commentThreads().insert(
            part="snippet",
            body={'snippet': {'videoId': video_id, 'topLevelComment': {'snippet': {'textOriginal': comment_text}}}}
        ).execute()
        print("💬 CTA Comment Posted")

    except Exception as e: print(f"❌ YouTube Error: {e}")

# --- 6. THE FACTORY ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    topic_obj = random.choice(TOPIC_POOL)
    
    length_desc = "35-second Short" if IS_SHORT else "3-minute deep-dive Documentary"
    loop_instruction = "End with an open-ended fragment for an infinite loop." if IS_SHORT else "Create a 3-part mystery structure."
    
    # --- STICKING TO RAW SCHEMA ---
    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Write a {length_desc} script about {topic_obj['topic']}. {loop_instruction} HOOK: Aggressive high-stakes statement.",
        config={
            'response_mime_type': 'application/json',
            'response_schema': GENAI_SCHEMA
        }
    )
    
    data = json.loads(response.text)
    final_clips = []
    
    for i, scene_data in enumerate(data['scenes']):
        a_file = f"voice_{i}.mp3"
        await edge_tts.Communicate(scene_data['text'], "en-US-ChristopherNeural", rate="+15%").save(a_file)
        audio = AudioFileClip(a_file)
        
        img = get_viral_asset(topic_obj, scene_data['search'])
        if img:
            clip = ImageClip(img).set_duration(audio.duration)
            clip = apply_motion(clip)
            caps = create_captions(scene_data['text'], audio.duration)
            final_clips.append(CompositeVideoClip([clip, caps]).set_audio(audio))

    if not final_clips: return
    
    video = concatenate_videoclips(final_clips, method="compose")
    
    if os.path.exists("background.mp3"):
        music = AudioFileClip("background.mp3").volumex(0.1).set_duration(video.duration)
        video = video.set_audio(CompositeAudioClip([video.audio, music]))

    output_file = "output.mp4"
    video.write_videofile(output_file, fps=30, codec="libx264", audio_codec="aac", bitrate="8000k")
    
    upload_and_pin(output_file, data['title'].upper(), data['description'])

if __name__ == "__main__":
    asyncio.run(start_factory())
