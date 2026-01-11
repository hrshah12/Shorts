import os, json, requests, re, random, asyncio, base64, time, glob
import numpy as np
from PIL import Image, ImageDraw

# --- PILLOW FIX ---
if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, resize, crop
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- CONFIG ---
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

# --- CORE UTILS ---

def get_cf(mode, prompt, scene_idx=None, traits=None, retries=5):
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    
    for attempt in range(retries):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 200:
                if mode in ['image', 'thumbnail']:
                    if r.content[:8] == b'\x89PNG\r\n\x1a\n': return r.content
                    print("   ⚠️ Bad Image Header. Retrying...")
                else: return r.json()
            time.sleep((attempt + 1) * 12)
        except: time.sleep(5)
    return None

def clean_json(raw):
    try:
        content = raw['response'] if isinstance(raw, dict) and 'response' in raw else str(raw)
        match = re.search(r"\{.*\}", content, re.DOTALL)
        return json.loads(match.group()) if match else None
    except: return None

# --- VFX ENGINE (WITH FLOW VECTORS) ---

def apply_advanced_vfx(clip, s, idx):
    f_x, f_y = s.get('foc', [0.5, 0.5])
    flow = s.get('flow', 'horizontal')
    
    # 1. Stateful Zoom & Flow
    base_scale = 1.2 + (idx * 0.4)
    cw, ch = int(W / base_scale), int(H / base_scale)
    
    # Flow Vector Calculation
    drift = 60 # pixels of movement
    def scroll(t):
        x_off, y_off = 0, 0
        if flow == 'horizontal': x_off = drift * (t / clip.duration)
        if flow == 'vertical': y_off = drift * (t / clip.duration)
        if flow == 'diagonal': 
            x_off = drift * (t / clip.duration)
            y_off = drift * (t / clip.duration)
            
        x1 = max(0, min(W - cw, int(f_x * W + x_off) - cw // 2))
        y1 = max(0, min(H - ch, int(f_y * H + y_off) - ch // 2))
        return [x1, y1, x1 + cw, y1 + ch]

    c = clip.fx(crop, x1=lambda t: scroll(t)[0], y1=lambda t: scroll(t)[1], 
                x2=lambda t: scroll(t)[2], y2=lambda t: scroll(t)[3]).resize(height=H)
    
    # 2. Tech Ring
    def ring(gf, t):
        fr = gf(t).astype(float)
        h, w = fr.shape[:2]
        tx, ty = int(f_x * w), int(f_y * h)
        Y, X = np.ogrid[:h, :w]
        dist = np.sqrt((X - tx)**2 + (Y - ty)**2)
        p = 35 + 10 * np.sin(6 * t)
        fr[(dist > p-2) & (dist < p+2)] = [0, 255, 255]
        return np.clip(fr, 0, 255).astype('uint8')
    
    label = TextClip(str(s.get('part', 'ANALYSIS')).upper(), fontsize=50, color='cyan', font='DejaVu-Sans-Bold', bg_color='black')
    label = label.set_position((f_x*W + 40, f_y*H - 40)).set_duration(clip.duration).set_opacity(0.8)
    
    return CompositeVideoClip([c.fl(ring), label])

# --- PRODUCTION ---

async def start_factory():
    topic = random.choice(["Quantum Computer Cooling", "Fusion Core Plasma", "Rocket Engine Manifold"])
    print(f"🎬 PRODUCTION: {topic}")

    meta = clean_json(get_cf("text", topic, scene_idx="meta"))
    if not meta: return
    traits, obj_id = meta.get('anchor_traits'), meta.get('id', 'OBJ')

    # 1. GATHER PHASE
    assets = []
    print("📥 GATHERING ASSETS...")
    for i in range(1, 5):
        s = clean_json(get_cf("text", topic, scene_idx=i, traits=traits))
        if not s: continue
        
        v_data = get_cf("voice", s['nar'])
        # FIX: Include Object ID and Traits for Flux continuity
        i_data = get_cf("image", f"Ref ID: {obj_id}, {traits}, {s['vis']}")
        
        if v_data and i_data:
            with open(f"v_{i}.mp3", "wb") as f: f.write(v_data)
            with open(f"i_{i}.png", "wb") as f: f.write(i_data)
            assets.append(s)
            print(f"   ✅ Scene {i} Locked.")

    # 2. THUMBNAIL PHASE
    print("🖼️ GENERATING THUMBNAIL...")
    thumb_data = get_cf("thumbnail", f"Cinematic hero shot of {topic}, {traits}, bold technical aesthetic")
    if thumb_data:
        with open("thumb.png", "wb") as f: f.write(thumb_data)

    # 3. ASSEMBLY PHASE
    clips = []
    for i, s in enumerate(assets, 1):
        audio = AudioFileClip(f"v_{i}.mp3")
        img = np.array(Image.open(f"i_{i}.png").convert("RGB"))
        c = ImageClip(img).set_duration(audio.duration)
        
        c = apply_advanced_vfx(c, s, i-1)
        
        # Subtitles (Word-by-word)
        words = s['nar'].split()
        w_dur = audio.duration / len(words)
        txts = []
        for j, word in enumerate(words):
            is_k = any(k.lower() in word.lower() for k in s.get('keys', []))
            t = TextClip(word.upper(), fontsize=135 if is_k else 115, color='yellow' if is_k else 'white', 
                         font='DejaVu-Sans-Bold', method='caption', size=(W*0.8, None))
            t = t.set_start(j*w_dur).set_duration(w_dur).set_position(('center', H*0.75))
            txts.append(t.fx(resize, lambda t: 1.0 + 0.15*(t/w_dur)))
            
        clips.append(CompositeVideoClip([c] + txts, size=(W,H)).set_audio(audio))

    # 4. EXPORT
    v_final = concatenate_videoclips(clips, method="compose")
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    # 5. UPLOAD (YouTube)
    try:
        creds = Credentials.from_authorized_user_info(json.loads(base64.b64decode(TOKEN_JSON_STR.strip().strip("'").strip('"'))))
        yt = build("youtube", "v3", credentials=creds)
        
        video = yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": meta['title'], "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        
        # Upload Thumbnail
        if os.path.exists("thumb.png"):
            yt.thumbnails().set(videoId=video['id'], media_body=MediaFileUpload("thumb.png")).execute()
            
        print(f"🚀 SUCCESS: {video['id']}")
    except Exception as e: print(f"❌ Upload Fail: {e}")

    # CLEANUP
    for f in glob.glob("v_*.mp3") + glob.glob("i_*.png") + ["out.mp4", "thumb.png"]:
        try: os.remove(f)
        except: pass

if __name__ == "__main__":
    asyncio.run(start_factory())
