import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle, random
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, CompositeVideoClip, CompositeAudioClip
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# --- MODE DETECTION ---
# IST 12AM (18:30 UTC) = Long Video | IST 12PM (06:30 UTC) = Short
IS_SHORT = os.getenv("IS_SHORT", "true").lower() == "true"
VIDEO_SIZE = (1080, 1920) if IS_SHORT else (1920, 1080)

# --- CONFIG ---
TOPIC_POOL = [
    {"topic": "Human Body Anomalies", "keywords": "anatomy biological medical nature"},
    {"topic": "Impossible Ancient Architecture", "keywords": "ancient ruins archaeology historical megalith"},
    {"topic": "Deep Sea Mysteries", "keywords": "underwater ocean floor deep sea marine"},
    {"topic": "Future Megastructures", "keywords": "sci-fi space station technology cinematic"},
    {"topic": "Alien Civilizations", "keywords": "deep space telescope cosmos mysterious"}
]

def get_yt_creds():
    return pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))

# --- IMAGE ENGINE ---
def get_viral_asset(topic_obj, query):
    try:
        # Search Term Fix: Force cinematic/historical accuracy
        search_query = f"{query} {topic_obj['keywords']} 4k cinematic"
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        r = requests.get(f"https://api.pexels.com/v1/search?query={search_query}&per_page=1", headers=headers).json()
        img_url = r['photos'][0]['src']['original']
        
        with open("raw.png", "wb") as f: f.write(requests.get(img_url).content)
        
        with Image.open("raw.png") as img:
            # Color Grading
            img = ImageEnhance.Contrast(img).enhance(1.2)
            img = ImageEnhance.Color(img).enhance(1.3)
            
            # Smart-Crop to correct ratio
            target_ratio = 9/16 if IS_SHORT else 16/9
            w, h = img.size
            if w/h > target_ratio:
                new_w = int(h * target_ratio)
                img = img.crop(((w - new_w)//2, 0, (w + new_w)//2, h))
            else:
                new_h = int(w / target_ratio)
                img = img.crop((0, (h - new_h)//2, w, (h + new_h)//2))
            
            img.resize(VIDEO_SIZE, Image.Resampling.LANCZOS).save("scene.png")
        return "scene.png"
    except: return None

# --- MOTION & CAPTIONS ---
def apply_motion(clip):
    def frame_processor(get_frame, t):
        img = get_frame(t)
        h, w = img.shape[:2]
        scale = 1.0 + (0.15 * (t / clip.duration)) # Smooth Zoom
        resized = cv2.resize(img, (int(w*scale), int(h*scale)), interpolation=cv2.INTER_LANCZOS4)
        sy, sx = (resized.shape[0]-h)//2, (resized.shape[1]-w)//2
        return resized[sy:sy+h, sx:sx+w]
    return clip.fl(frame_processor)

def create_captions(text, duration):
    txt_img = Image.new('RGBA', VIDEO_SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(txt_img)
    # Default fonts on Ubuntu runners
    try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 90 if IS_SHORT else 60)
    except: font = ImageFont.load_default()
    
    words = text.split()
    chunks = [" ".join(words[i:i+3]) for i in range(0, len(words), 3)] # Rapid-fire 3-word chunks
    full_text = "\n".join(chunks).upper()
    
    y_pos = 1400 if IS_SHORT else 850
    draw.multiline_text((VIDEO_SIZE[0]//2 + 4, y_pos + 4), full_text, font=font, fill="black", anchor="mm", align="center")
    draw.multiline_text((VIDEO_SIZE[0]//2, y_pos), full_text, font=font, fill="yellow", anchor="mm", align="center")
    return ImageClip(np.array(txt_img)).set_duration(duration)

# --- UPLOADER ---
def upload_to_youtube(file_path, title, desc):
    try:
        youtube = build('youtube', 'v3', credentials=get_yt_creds())
        youtube.videos().insert(
            part="snippet,status",
            body={'snippet': {'title': title, 'description': desc, 'categoryId': '28'},
                  'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}},
            media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
        ).execute()
        print(f"✅ Uploaded: {title}")
    except Exception as e: print(f"❌ Upload Failed: {e}")

# --- PRODUCTION ---
async def produce():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    topic_obj = random.choice(TOPIC_POOL)
    
    # Unified Prompt: Handles both Shorts (Infinite Loop) and Long Videos
    type_str = "Short" if IS_SHORT else "3-minute Documentary"
    prompt = f"Write a {type_str} script about {topic_obj['topic']}. If Short, end with a sentence fragment for a loop. JSON: {{'title':'','desc':'','scenes':[{{'text':'','search':''}}]}}"
    
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())

    final_clips = []
    for i, scene in enumerate(data['scenes']):
        a_path = f"v_{i}.mp3"
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+15%").save(a_path)
        audio = AudioFileClip(a_path)
        
        img_path = get_viral_asset(topic_obj, scene['search'])
        if img_path:
            clip = ImageClip(img_path).set_duration(audio.duration)
            clip = apply_motion(clip)
            caption = create_captions(scene['text'], audio.duration)
            final_clips.append(CompositeVideoClip([clip, caption]).set_audio(audio))

    video = concatenate_videoclips(final_clips, method="compose")
    if os.path.exists("background.mp3"):
        music = AudioFileClip("background.mp3").volumex(0.12).set_duration(video.duration)
        video = video.set_audio(CompositeAudioClip([video.audio, music]))

    fname = "final_short.mp4" if IS_SHORT else "final_video.mp4"
    video.write_videofile(fname, fps=30, bitrate="9000k")
    upload_to_youtube(fname, data['title'].upper(), data['desc'])

if __name__ == "__main__":
    asyncio.run(produce())
