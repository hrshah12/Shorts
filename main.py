import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle
import nest_asyncio
from google import genai
from PIL import Image
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

nest_asyncio.apply()

# --- AUTH & CONFIG ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
NASA_KEY = os.getenv("NASA_KEY")
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")
client = genai.Client(api_key=GEMINI_KEY)

def get_yt_creds():
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    return pickle.loads(raw_data)

# --- HIGH-RES IMAGE ENGINE ---
def get_cinematic_image(topic, query):
    try:
        if "space" in topic.lower():
            url = f"https://api.nasa.gov/planetary/apod?api_key={NASA_KEY or 'DEMO_KEY'}"
            r = requests.get(url).json()
            img_url = r.get('hdurl', r['url'])
        else:
            headers = {"Authorization": PEXELS_KEY}
            url = f"https://api.pexels.com/v1/search?query={query}&per_page=1"
            r = requests.get(url, headers=headers).json()
            img_url = r['photos'][0]['src']['original']
        
        img_data = requests.get(img_url).content
        with open("raw.png", "wb") as f: f.write(img_data)
        
        with Image.open("raw.png") as img:
            target_ratio = 9/16
            w, h = img.size
            if w/h > target_ratio:
                new_w = int(h * target_ratio)
                img = img.crop(((w - new_w)//2, 0, (w + new_w)//2, h))
            else:
                new_h = int(w / target_ratio)
                img = img.crop((0, (h - new_h)//2, w, (h + new_h)//2))
            img.resize((1080, 1920), Image.Resampling.LANCZOS).save("scene.png", quality=95)
        return "scene.png"
    except: return None

# --- SMOOTH CINEMATIC MOTION ---
def apply_smooth_zoom(clip, direction="in"):
    duration = clip.duration
    def frame_processor(get_frame, t):
        img = get_frame(t)
        h, w = img.shape[:2]
        scale = 1.0 + (0.15 * (t / duration)) if direction == "in" else 1.15 - (0.15 * (t / duration))
        new_h, new_w = int(h * scale), int(w * scale)
        resized = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)
        sy, sx = (new_h - h)//2, (new_w - w)//2
        return resized[sy:sy+h, sx:sx+w]
    return clip.fl(frame_processor)

# --- YOUTUBE UPLOADER ---
def upload_to_youtube(file_path, title, description):
    print(f"🚀 Uploading to YouTube: {title}")
    try:
        creds = get_yt_creds()
        youtube = build('youtube', 'v3', credentials=creds)
        request = youtube.videos().insert(
            part="snippet,status",
            body={
                'snippet': {'title': title, 'description': description, 'categoryId': '22'},
                'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}
            },
            media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
        )
        response = None
        while response is None:
            status, response = request.next_chunk()
        print(f"✅ Upload Successful! Video ID: {response['id']}")
    except Exception as e:
        print(f"❌ Upload Failed: {e}")

# --- PRODUCTION PIPELINE ---
async def produce():
    print("🚀 Crafting Script...")
    prompt = "Create a 45s high-energy Short. Topic: Space/History. JSON: {'topic': '', 'title': '', 'desc': '', 'scenes': [{'text': '', 'search': '', 'zoom': 'in'}]}"
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())

    final_clips = []
    for i, scene in enumerate(data['scenes']):
        a_path = f"audio_{i}.mp3"
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+12%").save(a_path)
        audio = AudioFileClip(a_path)
        
        img_path = get_cinematic_image(data['topic'], scene['search'])
        if img_path:
            clip = ImageClip(img_path).set_duration(audio.duration).set_audio(audio)
            clip = apply_smooth_zoom(clip, scene['zoom'])
            final_clips.append(clip)

    print("🎞️ Rendering...")
    video = concatenate_videoclips(final_clips, method="compose")
    video_file = "final_short.mp4"
    video.write_videofile(video_file, fps=30, codec="libx264", bitrate="8000k")
    
    # NEW: Trigger the upload
    upload_to_youtube(video_file, data['title'] + " #Shorts", data['desc'])

if __name__ == "__main__":
    asyncio.run(produce())
