import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, colorx, resize
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- PILLOW FIX ---
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

# --- CONFIG ---
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

# Engineering-focused topics
TOPIC_POOL = {
    "Physics": ["How a Jet Engine doesn't melt", "How Nuclear Fusion starts", "How a Tsunami forms"],
    "Ancient Tech": ["How the Pyramids were aligned", "The Mechanics of the Sudarshana Chakra", "How Greek Fire worked"],
    "Bio-Tech": ["How a Virus enters a cell", "How Neurons fire at 200mph", "How CRISPR edits DNA"],
    "Modern Wonders": ["How Starship lands upright", "How Maglev trains float", "How GPU ray-tracing works"]
}

def get_creds():
    raw = TOKEN_JSON_STR.strip().strip("'").strip('"')
    info = json.loads(base64.b64decode(raw)) if raw.startswith("eyJ") else json.loads(raw)
    return Credentials.from_authorized_user_info(info)

def get_cf(mode, prompt):
    os.makedirs("cache", exist_ok=True)
    cache_key = re.sub(r'[\W_]+', '', str(prompt))[:40]
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    if os.path.exists(cache_path):
        try: return json.load(open(cache_path)) if mode == 'text' else open(cache_path, 'rb').read()
        except: pass
    try:
        r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}", timeout=150)
        if r.status_code == 200:
            data = r.json() if mode == 'text' else r.content
            with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
                if mode == 'text': json.dump(data, f)
                else: f.write(data)
            return data
    except Exception as e: print(f"CF Error ({mode}):", e)
    return None

def create_subs(text, duration, highlights):
    words = str(text).split()
    w_dur = duration / len(words)
    clips = []
    for i, word in enumerate(words):
        clean = word.lower().strip(",.!?")
        is_key = clean in [w.lower() for w in (highlights or [])]
        f_size, f_color = (130, '#00FF00') if is_key else (110, 'white') # Neon green for tech feel
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font='DejaVu-Sans-Bold',
                        stroke_width=2, stroke_color='black', method='caption', size=(W*0.8, None))
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.7))
        clips.append(txt.fx(resize, lambda t: 1.0 + 0.1*(t/w_dur)))
    return CompositeVideoClip(clips, size=(W,H))

async def start_factory():
    # 1. Topic Selection
    cat = random.choice(list(TOPIC_POOL.keys()))
    topic = random.choice(TOPIC_POOL[cat])
    res = get_cf("text", topic)
    
    try:
        raw = res.get('response', res) if isinstance(res, dict) else res
        data = json.loads(re.search(r"\{.*\}", str(raw), re.DOTALL).group())
    except: return print("❌ Script Error")

    # 2. Rendering
    final_clips = []
    for idx, s in enumerate(data['scenes']):
        voice = get_cf("voice", s['narration'])
        # Flux Image Generation
        img = get_cf("image", s['visual_desc'])
        if not voice or not img: continue
        
        v_p, i_p = f"cache/v_{idx}.mp3", f"cache/i_{idx}.png"
        with open(v_p, "wb") as f: f.write(voice)
        with open(i_p, "wb") as f: f.write(img)
        
        audio = AudioFileClip(v_p)
        c = ImageClip(i_p).set_duration(audio.duration).resize(height=1920)
        
        # Smooth Technical Zoom (Inward)
        c = c.fx(resize, lambda t: 1.0 + 0.15*(t/audio.duration))
        
        subs = create_subs(s['narration'], audio.duration, s.get('keywords', []))
        final_clips.append(CompositeVideoClip([c, subs]).set_audio(audio))

    # 3. Assemble and Add Ambient Technical Sound
    if not final_clips: return
    v_final = concatenate_videoclips(final_clips, method="compose")
    
    # Simple Technical Fade-in/out
    v_final = v_final.fadein(0.5).fadeout(0.5)
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    # 4. Upload
    try:
        yt = build("youtube", "v3", credentials=get_creds())
        res = yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": data['title'], "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print(f"🚀 SUCCESS: {res['id']}")
    except Exception as e: print(f"❌ Upload Error: {e}")

if __name__ == "__main__":
    asyncio.run(start_factory())
