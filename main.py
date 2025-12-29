import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle, random
import nest_asyncio
from google import genai
from PIL import Image, ImageDraw, ImageFont
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, CompositeVideoClip, CompositeAudioClip
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

nest_asyncio.apply()

# --- 1. CONFIG & TOPICS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
NASA_KEY = os.getenv("NASA_KEY")
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")
client = genai.Client(api_key=GEMINI_KEY)

TOPIC_POOL = [
    "Mysterious Space Phenomenon", "Terrifying Deep Sea Discoveries",
    "Untold Human History Secrets", "Evidence of Alien Civilizations",
    "Shocking Facts about the Human Body", "Impossible Ancient Architecture",
    "How Complex Machines Actually Work"
]

# --- 2. AUTH HELPERS ---
def get_yt_creds():
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    return pickle.loads(raw_data)

# --- 3. CINEMATIC ASSET ENGINE ---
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

# --- 4. SMOOTH MOTION & CAPTIONS ---
def apply_smooth_zoom(clip, direction="in"):
    duration = clip.duration
    def frame_processor(get_frame, t):
        img = get_frame(t)
        h, w = img.shape[:2]
        scale = 1.0 + (0.15 * (t / duration)) if direction == "in" else 1.15 - (0.15 * (t / duration))
        resized = cv2.resize(img, (int(w*scale), int(h*scale)), interpolation=cv2.INTER_LANCZOS4)
        sy, sx = (resized.shape[0]-h)//2, (resized.shape[1]-w)//2
        return resized[sy:sy+h, sx:sx+w]
    return clip.fl(frame_processor)

def create_captions(text, duration):
    txt_img = Image.new('RGBA', (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(txt_img)
    try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 85)
    except: font = ImageFont.load_default()
    
    words = text.split()
    lines = [" ".join(words[i:i+3]) for i in range(0, len(words), 3)]
    full_text = "\n".join(lines).upper()
    draw.multiline_text((544, 1404), full_text, font=font, fill="black", anchor="mm", align="center")
    draw.multiline_text((540, 1400), full_text, font=font, fill="yellow", anchor="mm", align="center")
    return ImageClip(np.array(txt_img)).set_duration(duration)

# --- 5. YOUTUBE UPLOADER ---
def upload_to_youtube(file_path, title, description):
    try:
        creds = get_yt_creds()
        youtube = build('youtube', 'v3', credentials=creds)
        youtube.videos().insert(
            part="snippet,status",
            body={'snippet': {'title': title, 'description': description, 'categoryId': '28'},
                  'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}},
            media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
        ).execute()
        print("✅ Uploaded!")
    except Exception as e: print(f"❌ Upload Error: {e}")

# --- 6. MAIN PRODUCTION ---
async def main():
    topic = random.choice(TOPIC_POOL)
    print(f"🎬 Theme: {topic}")
    prompt = f"Create a 35s viral Short script about {topic}. SHOCKING HOOK start. END with a sentence fragment for an infinite loop. JSON: {{'title':'','desc':'','scenes':[{{'text':'','search':'','zoom':'in'}}]}}"
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())

    final_clips = []
    for i, scene in enumerate(data['scenes']):
        a_path = f"v_{i}.mp3"
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+15%").save(a_path)
        audio = AudioFileClip(a_path)
        img_path = get_cinematic_image(topic, scene['search'])
        if img_path:
            clip = ImageClip(img_path).set_duration(audio.duration)
            clip = apply_smooth_zoom(clip, scene['zoom'])
            caption = create_captions(scene['text'], audio.duration)
            final_clips.append(CompositeVideoClip([clip, caption]).set_audio(audio))

    video = concatenate_videoclips(final_clips, method="compose")
    if os.path.exists("background.mp3"):
        music = AudioFileClip("background.mp3").volumex(0.12).set_duration(video.duration)
        video = video.set_audio(CompositeAudioClip([video.audio, music]))

    video.write_videofile("final.mp4", fps=30, bitrate="8000k")
    upload_to_youtube("final.mp4", data['title'] + " #Shorts", data['desc'])

if __name__ == "__main__":
    asyncio.run(main())
