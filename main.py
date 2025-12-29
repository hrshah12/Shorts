import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle, random
from google import genai
from typing import List
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, CompositeVideoClip, CompositeAudioClip, afx
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# --- 1. SETTINGS & TREND SCANNER ---
IS_SHORT = os.getenv("IS_SHORT", "true").lower() == "true"
VIDEO_SIZE = (1080, 1920) if IS_SHORT else (1920, 1080)

def get_trending_topic():
    """Scans for trending news to pivot the video topic."""
    try:
        # Using a public news API or simple search scrape
        url = "https://newsapi.org/v2/top-headlines?category=science&language=en&apiKey=YOUR_NEWS_API_KEY"
        # If you don't have a NewsAPI key yet, it falls back to your TOPIC_POOL
        r = requests.get(url).json()
        return r['articles'][0]['title']
    except:
        return random.choice(["Ancient Architecture", "Deep Sea Discovery", "James Webb Telescope", "Human Brain Secrets"])

GENAI_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "thumb_text": {"type": "STRING"},
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"text": {"type": "STRING"}, "search": {"type": "STRING"}},
                "required": ["text", "search"]
            }
        }
    },
    "required": ["title", "description", "thumb_text", "scenes"]
}

# --- 2. AUDIO FIX: LOOPING LOGIC ---
def get_looped_background(audio_path, target_duration):
    """Fixes the OSError by looping the background music if it's too short."""
    audio = AudioFileClip(audio_path)
    if audio.duration < target_duration:
        # Loop the audio until it exceeds target_duration
        n_loops = int(np.ceil(target_duration / audio.duration))
        audio = concatenate_videoclips([audio] * n_loops).audio # MoviePy hack to loop audio
    return audio.subclip(0, target_duration).volumex(0.1)

# --- 3. REPLIER & THUMBNAIL LOGIC ---
def auto_reply_to_comments(youtube):
    try:
        client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
        request = youtube.commentThreads().list(part="snippet", myRating="like", maxResults=5)
        comments = request.execute().get('items', [])
        for item in comments:
            c_id = item['id']
            text = item['snippet']['topLevelComment']['snippet']['textDisplay']
            ai_res = client.models.generate_content(model="gemini-2.0-flash", contents=f"Reply to: {text}")
            youtube.comments().insert(part="snippet", body={"snippet": {"parentId": c_id, "textOriginal": ai_res.text[:100]}}).execute()
    except: pass

def create_thumbnail(image_path, text):
    with Image.open(image_path) as img:
        img = img.resize((1280, 720)).filter(ImageFilter.SHARPEN)
        img = ImageEnhance.Contrast(img).enhance(1.5)
        draw = ImageDraw.Draw(img)
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 120)
        except: font = ImageFont.load_default()
        draw.text((100, 500), text.upper(), font=font, fill="yellow", stroke_width=5, stroke_fill="black")
        img.save("thumbnail.jpg")
    return "thumbnail.jpg"

# --- 4. PRODUCTION ENGINE ---
async def start_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    creds = pickle.loads(base64.b64decode(os.getenv("TOKEN_JSON")))
    youtube = build('youtube', 'v3', credentials=creds)
    
    # Engagement First
    auto_reply_to_comments(youtube)

    # Trend-Based Topic
    current_trend = get_trending_topic()
    print(f"🔥 Trending Topic Found: {current_trend}")

    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Create a viral {'Short' if IS_SHORT else 'Documentary'} script about {current_trend}.",
        config={'response_mime_type': 'application/json', 'response_schema': GENAI_SCHEMA}
    )
    
    data = json.loads(response.text)
    final_clips = []
    hero_image = None
    
    for i, scene in enumerate(data['scenes']):
        a_file = f"v_{i}.mp3"
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+15%").save(a_file)
        audio = AudioFileClip(a_file)
        
        # Pexels Fetch
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        r = requests.get(f"https://api.pexels.com/v1/search?query={scene['search']}&per_page=1", headers=headers).json()
        img_url = r['photos'][0]['src']['original']
        img_raw = f"raw_{i}.png"
        with open(img_raw, "wb") as f: f.write(requests.get(img_url).content)
        
        if i == 0: hero_image = img_raw
        
        with Image.open(img_raw) as img:
            img.resize(VIDEO_SIZE).save(f"f_{i}.png")
        
        clip = ImageClip(f"f_{i}.png").set_duration(audio.duration).set_audio(audio)
        final_clips.append(clip)

    video = concatenate_videoclips(final_clips, method="compose")

    # --- THE FIX: AUDIO LOOPING ---
    if os.path.exists("background.mp3"):
        bg_audio = get_looped_background("background.mp3", video.duration)
        video = video.set_audio(CompositeAudioClip([video.audio, bg_audio]))

    video.write_videofile("output.mp4", fps=24, codec="libx264")
    
    thumb = create_thumbnail(hero_image, data['thumb_text']) if not IS_SHORT else None
    
    # Upload
    req = youtube.videos().insert(
        part="snippet,status",
        body={'snippet': {'title': data['title'], 'description': data['description'], 'categoryId': '28'},
              'status': {'privacyStatus': 'public'}},
        media_body=MediaFileUpload("output.mp4", chunksize=-1, resumable=True)
    )
    res = req.execute()
    if thumb:
        youtube.thumbnails().set(videoId=res['id'], media_body=MediaFileUpload(thumb)).execute()

if __name__ == "__main__":
    asyncio.run(start_factory())
