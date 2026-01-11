import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image, PIL.ImageDraw
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, resize, crop
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- CONFIG ---
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

# --- VFX HELPERS ---

def apply_callout_label(clip, text, coords):
    tx, ty = int(coords[0] * W), int(coords[1] * H)
    def ring_filter(gf, t):
        frame = gf(t).astype(float)
        Y, X = np.ogrid[:H, :W]
        dist = np.sqrt((X - tx)**2 + (Y - ty)**2)
        pulse = 35 + 10 * np.sin(6 * t)
        ring = (dist > pulse - 3) & (dist < pulse + 3)
        frame[ring] = [0, 255, 255]
        return np.clip(frame, 0, 255).astype('uint8')
    label = TextClip(str(text).upper(), fontsize=45, color='cyan', font='DejaVu-Sans-Bold', bg_color='black')
    label = label.set_position((tx + 50, ty - 50)).set_duration(clip.duration).set_opacity(0.8)
    return CompositeVideoClip([clip.fl(ring_filter), label])

def apply_stateful_zoom(clip, scene_idx, coords):
    base_scale = 1.0 + (scene_idx * 0.4)
    tx, ty = int(coords[0] * W), int(coords[1] * H)
    cw, ch = int(W / base_scale), int(H / base_scale)
    x1 = max(0, min(W - cw, tx - cw // 2))
    y1 = max(0, min(H - ch, ty - ch // 2))
    focused = crop(clip, x1=x1, y1=y1, width=cw, height=ch).resize(height=H)
    return focused.fx(resize, lambda t: 1.0 + 0.12 * (t / clip.duration))

# --- CORE UTILS ---

def get_creds():
    raw = TOKEN_JSON_STR.strip().strip("'").strip('"')
    info = json.loads(base64.b64decode(raw)) if raw.startswith("eyJ") else json.loads(raw)
    return Credentials.from_authorized_user_info(info)

def clean_json(res):
    try:
        content = res.get('response', '') if isinstance(res, dict) else str(res)
        match = re.search(r"\{.*\}", content, re.DOTALL)
        return json.loads(match.group()) if match else None
    except: return None

def get_cf(mode, prompt, scene_idx=None, traits=None):
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    
    r = requests.get(url, timeout=120)
    if r.status_code == 200:
        return r.json() if mode == 'text' else r.content
    return None

# --- PRODUCTION ---

async def start_factory():
    topic = random.choice(["Railgun Physics", "Jet Engine Ignition", "Fusion Reactor Core"])
    print(f"🎬 PRODUCTION STARTED: {topic}")

    # 1. Fetch Meta Info
    meta_raw = get_cf("text", topic, scene_idx="meta")
    meta = clean_json(meta_raw)
    if not meta: return print("❌ Meta Failure")
    
    traits = meta.get('anchor_traits', 'technical details')
    anchor_id = meta.get('id', 'OBJ')
    
    final_clips = []
    
    # 2. Fetch Scenes Iteratively (Failure-Proof)
    for idx in range(1, 5):
        print(f"   Fetching Scene {idx}...")
        s_raw = get_cf("text", topic, scene_idx=idx, traits=traits)
        s = clean_json(s_raw)
        if not s: continue
        
        voice = get_cf("voice", s['nar'])
        img = get_cf("image", f"Object {anchor_id}, {traits}: {s['vis']}")
        if not voice or not img: continue
        
        with open(f"cache_v{idx}.mp3", "wb") as f: f.write(voice)
        with open(f"cache_i{idx}.png", "wb") as f: f.write(img)
        
        audio = AudioFileClip(f"cache_v{idx}.mp3")
        c = ImageClip(f"cache_i{idx}.png").set_duration(audio.duration)
        
        c = apply_stateful_zoom(c, idx-1, coords=s.get('foc', [0.5, 0.5]))
        c = apply_callout_label(c, s.get('part', 'DETAIL'), s.get('foc', [0.5, 0.5]))
        
        if idx == 1:
            c = c.fl(lambda gf, t: lum_contrast(gf(t), 0, 0.6 if t < 0.4 else 0))

        # Simple Subtitles
        txt = TextClip(s['nar'].upper(), fontsize=100, color='white', font='DejaVu-Sans-Bold',
                       method='caption', size=(W*0.8, None)).set_duration(audio.duration).set_position(('center', H*0.75))
        
        final_clips.append(CompositeVideoClip([c, txt], size=(W,H)).set_audio(audio))

    if not final_clips: return
    
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final.write_videofile("out.mp4", fps=24, codec="libx264")

    # Upload
    try:
        yt = build("youtube", "v3", credentials=get_creds())
        yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": meta.get('title', topic), "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("🚀 SUCCESS")
    except Exception as e: print(f"❌ Upload Error: {e}")

if __name__ == "__main__":
    asyncio.run(start_factory())
