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
    """Repairs and extracts JSON from potentially broken strings."""
    try:
        content = data.get('response', str(data)) if isinstance(data, dict) else str(data)
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            # Attempt to fix a cut-off JSON by adding closing braces
            if content.count('{') > content.count('}'):
                content += '}' * (content.count('{') - content.count('}'))
                match = re.search(r"\{.*\}", content, re.DOTALL)
        
        if match:
            return json.loads(match.group())
        return None
    except Exception as e:
        print(f"   ⚠️ Repair attempt failed: {e}")
        return None

def get_cf(mode, prompt, scene_idx=None, traits=None):
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 200:
                if mode in ['image', 'thumbnail']:
                    if r.content[:8] == b'\x89PNG\r\n\x1a\n': return r.content
                else:
                    return r.json()
            time.sleep(10)
        except:
            time.sleep(5)
    return None

async def start_factory():
    topic = random.choice(["Quantum Bit", "Jet Turbine", "Nuclear Fusion"])
    print(f"🎬 PRODUCTION: {topic}")

    # 1. BLUEPRINT
    meta_data = get_cf("text", topic, scene_idx="meta")
    meta = extract_json(meta_data)
    
    if not meta:
        print(f"❌ BLUEPRINT FAILED. Content: {meta_data}")
        return

    traits = meta.get('traits', 'technical')
    print(f"   ✅ Blueprint: {meta.get('title', topic)}")

    # 2. ASSETS
    assets = []
    for i in range(1, 5):
        print(f"   📥 Scene {i}...")
        s_data = get_cf("text", topic, i, traits)
        s = extract_json(s_data)
        if not s: continue

        img = get_cf("image", f"ID:{meta.get('id','01')}, {traits}, {s.get('vis','')}")
        aud = get_cf("voice", s.get('nar',''))

        if img and aud:
            with open(f"i_{i}.png", "wb") as f: f.write(img)
            with open(f"v_{i}.mp3", "wb") as f: f.write(aud)
            assets.append(s)

    if not assets: return

    # 3. RENDER
    clips = []
    for i, s in enumerate(assets, 1):
        audio = AudioFileClip(f"v_{i}.mp3")
        img_arr = np.array(Image.open(f"i_{i}.png").convert("RGB"))
        c = ImageClip(img_arr).set_duration(audio.duration)
        
        # Simple zoom
        scale = 1.3
        cw, ch = int(W/scale), int(H/scale)
        c = c.fx(crop, x1=(W-cw)//2, y1=(H-ch)//2, x2=(W+cw)//2, y2=(H+ch)//2).resize(height=H)
        
        txt = TextClip(s.get('nar','').upper(), fontsize=60, color='white', font='DejaVu-Sans-Bold', 
                       method='caption', size=(W*0.8, None)).set_duration(audio.duration).set_position(('center', H*0.8))
        clips.append(CompositeVideoClip([c, txt]).set_audio(audio))

    # 4. EXPORT & UPLOAD
    v_final = concatenate_videoclips(clips, method="compose")
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    try:
        raw_token = json.loads(base64.b64decode(TOKEN_JSON_STR.strip().strip("'").strip('"')))
        creds = Credentials.from_authorized_user_info(raw_token)
        yt = build("youtube", "v3", credentials=creds)
        yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": meta.get('title', topic), "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("🚀 UPLOAD SUCCESS")
    except Exception as e:
        print(f"❌ UPLOAD ERROR: {e}")

    # CLEANUP
    for f in glob.glob("v_*.mp3") + glob.glob("i_*.png") + ["out.mp4"]:
        if os.path.exists(f): os.remove(f)

if __name__ == "__main__":
    asyncio.run(start_factory())
