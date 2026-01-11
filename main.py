import os, json, requests, re, random, asyncio, time, glob
import numpy as np
from PIL import Image

# --- CRITICAL: FIX PILLOW 10+ ---
if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

from moviepy.editor import *
from moviepy.video.fx.all import crop, resize
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- CONFIG ---
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

def get_cf(mode, prompt, scene_idx=None, traits=None):
    """Wait and Retry Logic to ensure Cloudflare returns data."""
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    
    for attempt in range(5): # Try 5 times per asset
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 200:
                if mode in ['image', 'thumbnail']:
                    if r.content[:8] == b'\x89PNG\r\n\x1a\n':
                        return r.content
                else:
                    return r.json()
            
            wait_time = (attempt + 1) * 20 # 20s, 40s, 60s...
            print(f"   ⚠️ Cloudflare Busy ({r.status_code}). Scene {scene_idx} Retrying in {wait_time}s...")
            time.sleep(wait_time)
        except Exception as e:
            print(f"   ⚠️ Connection Error: {e}. Retrying...")
            time.sleep(10)
    return None

def extract_json(data):
    try:
        content = data['response'] if isinstance(data, dict) and 'response' in data else str(data)
        match = re.search(r"\{.*\}", content, re.DOTALL)
        return json.loads(match.group()) if match else None
    except: return None

async def start_factory():
    topic = random.choice(["Quantum Processor", "Fusion Core", "Jet Turbine"])
    print(f"🎬 STARTING PRODUCTION: {topic}")

    # 1. GET BLUEPRINT
    meta_raw = get_cf("text", topic, scene_idx="meta")
    meta = extract_json(meta_raw)
    if not meta: 
        print("❌ FAILED TO GET BLUEPRINT. ABORTING.")
        return

    traits = meta.get('anchor_traits', 'technical')
    obj_id = meta.get('id', 'OBJ_1')
    
    # 2. GATHER & VERIFY (The Blocking Phase)
    assets = []
    print("📥 GATHERING ASSETS (This may take several minutes)...")
    
    for i in range(1, 5):
        s_raw = get_cf("text", topic, i, traits)
        s = extract_json(s_raw)
        if not s: continue
        
        # Verify Image & Audio actually exist
        img_data = get_cf("image", f"ID:{obj_id}, {traits}, {s['vis']}")
        aud_data = get_cf("voice", s['nar'])
        
        if img_data and aud_data:
            with open(f"i_{i}.png", "wb") as f: f.write(img_data)
            with open(f"v_{i}.mp3", "wb") as f: f.write(aud_data)
            assets.append(s)
            print(f"   ✅ Scene {i} Verified and Saved.")
        else:
            print(f"   ❌ FAILED TO GATHER SCENE {i}. MOVIE ABORTED.")
            return

    # 3. MOVIE RENDERING (Only starts if assets are 100% ready)
    print("🎬 ALL ASSETS READY. RENDERING MOVIE...")
    clips = []
    for i, s in enumerate(assets, 1):
        audio = AudioFileClip(f"v_{i}.mp3")
        img = np.array(Image.open(f"i_{i}.png").convert("RGB"))
        
        # Basic Zoom VFX
        c = ImageClip(img).set_duration(audio.duration)
        scale = 1.2 + (i * 0.2)
        cw, ch = int(W/scale), int(H/scale)
        c = c.fx(crop, x1=(W-cw)//2, y1=(H-ch)//2, x2=(W+cw)//2, y2=(H+ch)//2).resize(height=H)
        
        # Subtitles
        txt = TextClip(s['nar'].upper(), fontsize=70, color='white', font='DejaVu-Sans-Bold', 
                       method='caption', size=(W*0.8, None)).set_duration(audio.duration).set_position(('center', H*0.8))
        
        clips.append(CompositeVideoClip([c, txt]).set_audio(audio))

    final_video = concatenate_videoclips(clips, method="compose")
    final_video.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    # 4. UPLOAD
    print("🚀 UPLOADING TO YOUTUBE...")
    try:
        # Decode credentials
        raw_creds = json.loads(base64.b64decode(TOKEN_JSON_STR.strip().strip("'").strip('"')))
        creds = Credentials.from_authorized_user_info(raw_creds)
        yt = build("youtube", "v3", credentials=creds)
        
        yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": meta['title'], "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("✅ UPLOAD SUCCESSFUL")
    except Exception as e:
        print(f"❌ UPLOAD FAILED: {e}")

    # CLEANUP
    for f in glob.glob("v_*.mp3") + glob.glob("i_*.png") + ["out.mp4"]:
        if os.path.exists(f): os.remove(f)

if __name__ == "__main__":
    asyncio.run(start_factory())
