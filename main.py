import os, json, requests, re, random, asyncio, time, glob, base64
import numpy as np
from PIL import Image

# --- PILLOW COMPATIBILITY ---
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

def extract_json(data):
    """Extremely robust JSON extractor."""
    try:
        # If Cloudflare wrapped the response in a 'response' key
        content = data.get('response', str(data)) if isinstance(data, dict) else str(data)
        # Find everything between the first '{' and the last '}'
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if match:
            return json.loads(match.group())
        return None
    except Exception as e:
        print(f"   ⚠️ JSON Parse Error: {e}")
        return None

def get_cf(mode, prompt, scene_idx=None, traits=None):
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    
    for attempt in range(5):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 200:
                if mode in ['image', 'thumbnail']:
                    if r.content[:8] == b'\x89PNG\r\n\x1a\n': return r.content
                else:
                    return r.json()
            
            wait = (attempt + 1) * 15
            print(f"   ⚠️ Attempt {attempt+1} failed ({r.status_code}). Retrying in {wait}s...")
            time.sleep(wait)
        except Exception as e:
            time.sleep(10)
    return None

async def start_factory():
    topic = random.choice(["Jet Turbine Engine", "Plasma Fusion Reactor", "Quantum Bit Logic"])
    print(f"🎬 STARTING PRODUCTION: {topic}")

    # 1. GET BLUEPRINT (The Meta Scene)
    meta_data = get_cf("text", topic, scene_idx="meta")
    meta = extract_json(meta_data)
    
    if not meta:
        print(f"❌ FAILED TO GET BLUEPRINT. DATA RECEIVED: {meta_data}")
        return

    traits = meta.get('anchor_traits', 'industrial technical')
    obj_id = meta.get('id', 'OBJ_01')
    print(f"   ✅ Blueprint Acquired: {meta['title']}")

    # 2. ASSET GATHERING
    assets = []
    for i in range(1, 5):
        print(f"   📥 Gathering Scene {i}/4...")
        s_data = get_cf("text", topic, i, traits)
        s = extract_json(s_data)
        
        if not s:
            print(f"   ⚠️ Skipping scene {i} (Text error)")
            continue

        img = get_cf("image", f"Ref:{obj_id}, {traits}, {s['vis']}")
        aud = get_cf("voice", s['nar'])

        if img and aud:
            with open(f"i_{i}.png", "wb") as f: f.write(img)
            with open(f"v_{i}.mp3", "wb") as f: f.write(aud)
            assets.append(s)
            print(f"      ✅ Scene {i} Assets Saved.")
        else:
            print(f"      ❌ Scene {i} Asset Failure.")

    if not assets:
        print("❌ NO SCENES GENERATED. ABORTING.")
        return

    # 3. ASSEMBLY
    print("🎬 RENDERING VIDEO...")
    final_clips = []
    for i, s in enumerate(assets, 1):
        audio = AudioFileClip(f"v_{i}.mp3")
        img_arr = np.array(Image.open(f"i_{i}.png").convert("RGB"))
        
        # Clip & Zoom
        c = ImageClip(img_arr).set_duration(audio.duration)
        scale = 1.3 + (i * 0.1)
        cw, ch = int(W/scale), int(H/scale)
        c = c.fx(crop, x1=(W-cw)//2, y1=(H-ch)//2, x2=(W+cw)//2, y2=(H+ch)//2).resize(height=H)
        
        # Basic Subtitles
        txt = TextClip(s['nar'].upper(), fontsize=60, color='white', font='DejaVu-Sans-Bold', 
                       method='caption', size=(W*0.8, None)).set_duration(audio.duration).set_position(('center', H*0.8))
        
        final_clips.append(CompositeVideoClip([c, txt]).set_audio(audio))

    # 4. EXPORT & UPLOAD
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    try:
        raw_token = json.loads(base64.b64decode(TOKEN_JSON_STR.strip().strip("'").strip('"')))
        creds = Credentials.from_authorized_user_info(raw_token)
        yt = build("youtube", "v3", credentials=creds)
        yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": meta['title'], "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("🚀 YOUTUBE UPLOAD SUCCESSFUL")
    except Exception as e:
        print(f"❌ UPLOAD ERROR: {e}")

    # CLEANUP
    for f in glob.glob("v_*.mp3") + glob.glob("i_*.png") + ["out.mp4"]:
        if os.path.exists(f): os.remove(f)

if __name__ == "__main__":
    asyncio.run(start_factory())
