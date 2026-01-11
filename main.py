import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, colorx
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- PILLOW COMPATIBILITY FIX ---
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

# --- CONFIG ---
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

TOPIC_POOL = {
    "Indian Mythology": ["Sudarshana Chakra Secrets", "Hanuman Lifting Sanjeevani Mountain", "Mystery of Pushpaka Vimana", "How Brahmastra Was Described", "Ashwatthama Curse Explained"],
    "Human Biology": ["Speed of a Human Sneeze", "How Fast Your Brain Thinks", "Why Humans Dream", "How Memory Is Stored", "How Adrenaline Works"],
    "Space & Universe": ["What Happens Inside a Black Hole", "Can Time Stop", "Dark Matter Explained", "How Big Is the Universe", "What If the Sun Disappeared"],
    "Engineering & Technology": ["How GPS Works", "How Submarines Don’t Sink", "How Fighter Jets Turn", "How Elevators Don’t Fall", "How Nuclear Reactors Work"],
    "Mysteries & Unsolved": ["Bermuda Triangle Mystery", "Dyatlov Pass Incident", "Voynich Manuscript", "DB Cooper Case", "Nazca Lines Mystery"],
    "Psychology & Human Behavior": ["Why Humans Procrastinate", "Why We Get Déjà Vu", "Why We Fall in Love", "How Habits Form", "Why Fear Feels Real"]
}

# --- HELPERS ---
def get_creds():
    if not TOKEN_JSON_STR or len(TOKEN_JSON_STR.strip()) == 0:
        print("❌ ERROR: TOKEN_JSON secret is EMPTY.")
        raise ValueError("TOKEN_JSON environment variable is empty")
    
    try:
        raw_val = TOKEN_JSON_STR.strip().strip("'").strip('"')
        
        # Detect and decode Base64 if necessary
        if raw_val.startswith("eyJ"):
            print("📦 Base64 token detected, decoding...")
            decoded_bytes = base64.b64decode(raw_val)
            info = json.loads(decoded_bytes)
        else:
            print("📝 Raw JSON token detected.")
            info = json.loads(raw_val)
            
        return Credentials.from_authorized_user_info(info)
    except Exception as e:
        print(f"❌ AUTH ERROR: {e}")
        raise

def sanitize_title(t):
    t = re.sub(r'[^\w\s]', '', str(t))
    return t[:60]

def get_cf(mode, prompt):
    cache_key = re.sub(r'[\W_]+', '', prompt)[:30]
    os.makedirs("cache", exist_ok=True)
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    
    if os.path.exists(cache_path):
        try:
            if mode == 'text':
                with open(cache_path, 'r') as f: return json.load(f)
            else:
                with open(cache_path, 'rb') as f: return f.read()
        except: pass

    try:
        r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(prompt)}", timeout=120)
        if r.status_code == 200:
            data = r.json() if mode == 'text' else r.content
            with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
                if mode == 'text': json.dump(data, f)
                else: f.write(data)
            return data
    except Exception as e:
        print(f"CF API Error ({mode}):", e)
    return None

def get_weighted_topic(topic_pool):
    try:
        if os.path.exists("analytics.json"):
            with open("analytics.json", "r") as f: logs = json.load(f)
            counts = {cat: 0 for cat in topic_pool.keys()}
            for l in logs:
                cat = l.get("category")
                if cat in counts: counts[cat] += 1
            categories = list(topic_pool.keys())
            weights = [1 + counts[cat] for cat in categories]
            chosen_cat = random.choices(categories, weights=weights, k=1)[0]
        else:
            chosen_cat = random.choice(list(topic_pool.keys()))
        return chosen_cat, random.choice(topic_pool[chosen_cat])
    except:
        cat = random.choice(list(topic_pool.keys()))
        return cat, random.choice(topic_pool[cat])

# --- RENDERING ---
def apply_style(clip, emotion):
    if emotion == "shock": return lum_contrast(clip, lum=10, contrast=0.5).fx(colorx, 1.3)
    if emotion in ["mystery","horror"]: return lum_contrast(clip, lum=-30, contrast=0.4)
    if emotion in ["awe","inspiration"]: return lum_contrast(clip, lum=5, contrast=0.2).fx(colorx, 1.4)
    return clip

def create_subs(text, duration, highlights):
    words = str(text).split()
    if not words: return ColorClip((W,H), color=(0,0,0)).set_duration(duration)
    w_dur = duration / len(words)
    clips = []
    SAFE_FONT = 'DejaVu-Sans-Bold'
    for i, word in enumerate(words):
        txt = TextClip(word.upper(), fontsize=100, color='white', font=SAFE_FONT,
                        stroke_width=3, stroke_color='black', size=(W*0.8,None), method='caption')
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.65))
        clips.append(txt)
    return CompositeVideoClip(clips, size=(W,H))

def upload_to_yt(video_p, thumb_p, script):
    creds = get_creds()
    youtube = build("youtube", "v3", credentials=creds)
    
    insert_req = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": sanitize_title(script.get('title', 'Daily Discovery')),
                "description": script.get('description', 'Fascinating facts! #shorts'),
                "categoryId": "27"
            },
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload(video_p, chunksize=-1, resumable=True)
    ).execute()
    
    if os.path.exists(thumb_p):
        try:
            youtube.thumbnails().set(videoId=insert_req['id'], media_body=MediaFileUpload(thumb_p)).execute()
        except: print("Thumbnail upload failed.")
    
    return insert_req['id']

async def start_factory():
    script, final_topic, final_category = None, None, None
    for _ in range(8):
        cat, sub_topic = get_weighted_topic(TOPIC_POOL)
        print(f"📡 Trying: {sub_topic}")
        res = get_cf("text", sub_topic)
        if res:
            try:
                raw = res.get('response', res) if isinstance(res, dict) else res
                match = re.search(r"\{.*\}", str(raw), re.DOTALL)
                script = json.loads(match.group())
                if script and ('scenes' in script or 'script' in script):
                    final_topic, final_category = sub_topic, cat
                    break
            except: continue
    
    if not script: return print("❌ No script generated.")

    final_clips = []
    scenes = script.get('scenes', script.get('script', []))
    for idx, s in enumerate(scenes):
        txt = s.get('text', s.get('dialogue', ''))
        voice = get_cf("voice", txt)
        img_data = get_cf("image", s.get('visuals', [final_topic])[0])
        
        if voice and img_data:
            v_p, i_p = f"cache/v_{idx}.mp3", f"cache/i_{idx}.png"
            with open(v_p, "wb") as f: f.write(voice)
            with open(i_p, "wb") as f: f.write(img_data)
            
            audio = AudioFileClip(v_p)
            c = ImageClip(i_p).set_duration(audio.duration).resize(height=1920)
            c = apply_style(c, s.get('emotion', 'awe')).set_audio(audio)
            subs = create_subs(txt, audio.duration, s.get('keywords', []))
            final_clips.append(CompositeVideoClip([c, subs]))

    if not final_clips: return print("❌ No video clips created.")
    
    v = concatenate_videoclips(final_clips, method="compose")
    v = v.subclip(0, min(v.duration, 59.5))
    v.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    thumb_data = get_cf("thumbnail", final_topic)
    if thumb_data:
        with open("thumb.png","wb") as f: f.write(thumb_data)
        
    try:
        vid_id = upload_to_yt("out.mp4", "thumb.png", script)
        print(f"🚀 Success! Video ID: {vid_id}")
        
        # Save to analytics
        log = {"topic": final_topic, "category": final_category, "id": vid_id}
        logs = []
        if os.path.exists("analytics.json"):
            with open("analytics.json", "r") as f:
                try: logs = json.load(f)
                except: pass
        logs.append(log)
        with open("analytics.json", "w") as f: json.dump(logs, f, indent=2)
            
    except Exception as e:
        print(f"Upload failed: {e}")
    
    v.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
