import os, json, requests, re, random, asyncio, time, glob, base64
import numpy as np
from PIL import Image
from moviepy.editor import *
from moviepy.video.fx.all import crop, resize
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- CONFIG ---
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

def robust_json(data):
    """The 'Tester' logic: Fixes broken AI strings."""
    try:
        content = data.get('response', str(data)) if isinstance(data, dict) else str(data)
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if match: return json.loads(match.group())
    except: pass
    return None

def get_cf(mode, prompt, scene_idx=None, traits=None):
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    for _ in range(3):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 200:
                if mode == 'image' and r.content[:8] != b'\x89PNG\r\n\x1a\n': continue
                return r.content if mode in ['image', 'voice'] else r.json()
        except: time.sleep(5)
    return None

async def start_factory():
    topic = random.choice(["Quantum Logic", "Fusion Energy", "Jet Propulsion"])
    print(f"🎬 TESTING CASE: {topic}")

    # STAGE 1: TEST BLUEPRINT
    meta = None
    while not meta:
        print("   🔍 Testing Blueprint...")
        meta = robust_json(get_cf("text", topic, "meta"))
        if not meta: time.sleep(10)

    traits = meta.get('traits', 'technical')
    print(f"   ✅ Blueprint Passed: {meta['title']}")

    # STAGE 2: GATHER ASSETS
    scenes = []
    for i in range(1, 5):
        print(f"   📥 Scene {i} verification...")
        s = robust_json(get_cf("text", topic, i, traits))
        if not s: continue
        
        img = get_cf("image", f"ID:{meta.get('id','01')}, {traits}, {s.get('vis','')}")
        aud = get_cf("voice", s.get('nar',''))
        
        if img and aud:
            with open(f"i_{i}.png", "wb") as f: f.write(img)
            with open(f"v_{i}.mp3", "wb") as f: f.write(aud)
            scenes.append(s)

    # STAGE 3: RENDER (Only if all tests passed)
    if len(scenes) < 2: return print("❌ Insufficient data for render.")

    clips = []
    for i, s in enumerate(scenes, 1):
        audio = AudioFileClip(f"v_{i}.mp3")
        img_clip = ImageClip(np.array(Image.open(f"i_{i}.png").convert("RGB"))).set_duration(audio.duration)
        img_clip = img_clip.fx(resize, height=H).fx(crop, x_center=W/2, y_center=H/2, width=W, height=H)
        
        txt = TextClip(s.get('nar','').upper(), fontsize=60, color='white', font='DejaVu-Sans-Bold', 
                       method='caption', size=(W*0.8, None)).set_duration(audio.duration).set_position(('center', H*0.8))
        clips.append(CompositeVideoClip([img_clip, txt]).set_audio(audio))

    concatenate_videoclips(clips).write_videofile("out.mp4", fps=24, codec="libx264")

    # STAGE 4: UPLOAD
    try:
        raw_token = json.loads(base64.b64decode(TOKEN_JSON_STR.strip().strip("'").strip('"')))
        yt = build("youtube", "v3", credentials=Credentials.from_authorized_user_info(raw_token))
        yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": meta['title'], "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("🚀 SUCCESS")
    except Exception as e: print(f"❌ UPLOAD ERROR: {e}")

    # CLEANUP
    for f in glob.glob("v_*.mp3") + glob.glob("i_*.png") + ["out.mp4"]:
        if os.path.exists(f): os.remove(f)

if __name__ == "__main__":
    asyncio.run(start_factory())
