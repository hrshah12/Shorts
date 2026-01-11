import os, json, requests, re, random, asyncio, base64, time
import numpy as np
from PIL import Image, ImageDraw

# --- CRITICAL FIX: PILLOW 10+ COMPATIBILITY ---
if not hasattr(Image, 'ANTIALIAS'):
    Image.ANTIALIAS = Image.LANCZOS

from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, resize, crop
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- CONFIG ---
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

# --- VFX ENGINE ---

def apply_callout_label(clip, text, coords):
    # Normalized coords [0, 1]
    f_x, f_y = coords[0], coords[1]
    
    def ring_filter(gf, t):
        frame = gf(t).astype(float)
        # Use actual frame dimensions to prevent IndexError
        h, w = frame.shape[:2]
        tx, ty = int(f_x * w), int(f_y * h)
        
        Y, X = np.ogrid[:h, :w]
        dist = np.sqrt((X - tx)**2 + (Y - ty)**2)
        pulse = 35 + 10 * np.sin(6 * t)
        
        # Create boolean mask
        ring = (dist > pulse - 3) & (dist < pulse + 3)
        # Apply color only where mask matches frame
        frame[ring] = [0, 255, 255] 
        return np.clip(frame, 0, 255).astype('uint8')
    
    label = TextClip(str(text).upper(), fontsize=45, color='cyan', font='DejaVu-Sans-Bold', bg_color='black')
    label = label.set_position((f_x*W + 50, f_y*H - 50)).set_duration(clip.duration).set_opacity(0.8)
    return CompositeVideoClip([clip.fl(ring_filter), label])

def apply_stateful_zoom(clip, scene_idx, coords):
    base_scale = 1.0 + (scene_idx * 0.45)
    tx, ty = int(coords[0] * W), int(coords[1] * H)
    cw, ch = int(W / base_scale), int(H / base_scale)
    
    # Ensure crop stays within original bounds
    x1 = max(0, min(W - cw, tx - cw // 2))
    y1 = max(0, min(H - ch, ty - ch // 2))
    
    focused = crop(clip, x1=x1, y1=y1, width=cw, height=ch).resize(height=H)
    # Slow drift zoom
    return focused.fx(resize, lambda t: 1.0 + 0.12 * (t / clip.duration))

# --- CORE UTILS ---

def get_creds():
    raw = TOKEN_JSON_STR.strip().strip("'").strip('"')
    info = json.loads(base64.b64decode(raw)) if raw.startswith("eyJ") else json.loads(raw)
    return Credentials.from_authorized_user_info(info)

def clean_json_extract(raw_data):
    try:
        if isinstance(raw_data, dict) and 'response' in raw_data:
            content = raw_data['response']
            if isinstance(content, dict): return content
            content = str(content)
        else:
            content = str(raw_data)
        match = re.search(r"\{.*\}", content, re.DOTALL)
        return json.loads(match.group()) if match else None
    except: return None

def get_cf(mode, prompt, scene_idx=None, traits=None, retries=3):
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    
    for attempt in range(retries):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 200:
                if mode == 'image' and not r.content[:8] == b'\x89PNG\r\n\x1a\n':
                    raise ValueError("Bad PNG Header")
                return r.json() if mode == 'text' else r.content
            time.sleep((attempt + 1) * 10)
        except:
            time.sleep(5)
    return None

def create_placeholder(text):
    img = Image.new('RGB', (W, H), color=(10, 15, 25))
    d = ImageDraw.Draw(img)
    d.text((W//2 - 150, H//2), f"RENDERING {text[:12]}...", fill=(0, 255, 255))
    return np.array(img)

# --- PRODUCTION ---

async def start_factory():
    topic = random.choice(["Jet Engine Turbine", "Fusion Reactor Core", "Particle Accelerator"])
    print(f"🎬 PRODUCTION: {topic}")

    meta = clean_json_extract(get_cf("text", topic, scene_idx="meta"))
    if not meta: return print("❌ Meta Failure")
    
    traits = meta.get('anchor_traits', 'metallic technical detail')
    final_clips = []
    
    for idx in range(1, 5):
        print(f"   Building Scene {idx}/4...")
        s = clean_json_extract(get_cf("text", topic, scene_idx=idx, traits=traits))
        if not s: continue
        
        v_data = get_cf("voice", s.get('nar', ''))
        time.sleep(2)
        i_data = get_cf("image", f"Object {meta.get('id', 'ID')}, {traits}, {s.get('vis', '')}")
        
        if not v_data: continue
        
        v_path = f"v_{idx}.mp3"
        with open(v_path, "wb") as f: f.write(v_data)
        
        if i_data:
            with open(f"i_{idx}.png", "wb") as f: f.write(i_data)
            img_arr = np.array(Image.open(f"i_{idx}.png").convert("RGB"))
        else:
            img_arr = create_placeholder(s.get('vis', 'Component'))
        
        audio = AudioFileClip(v_path)
        c = ImageClip(img_arr).set_duration(audio.duration)
        
        # Apply Filters
        if idx == 1:
            c = c.fx(lum_contrast, lum=0, contrast=0.4)

        c = apply_stateful_zoom(c, idx-1, coords=s.get('foc', [0.5, 0.5]))
        c = apply_callout_label(c, s.get('part', 'MODULE'), s.get('foc', [0.5, 0.5]))

        # Subtitles
        words = str(s.get('nar', '')).split()
        w_dur = audio.duration / len(words)
        txt_clips = []
        for i, word in enumerate(words):
            is_key = any(k.lower() in word.lower() for k in s.get('keys', []))
            t = TextClip(word.upper(), fontsize=130 if is_key else 110,
                         color='yellow' if is_key else 'white', font='DejaVu-Sans-Bold',
                         method='caption', size=(W*0.8, None))
            t = t.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.75))
            txt_clips.append(t.fx(resize, lambda t: 1.0 + 0.1*(t/w_dur)))
        
        final_clips.append(CompositeVideoClip([c] + txt_clips, size=(W,H)).set_audio(audio))
        time.sleep(5)

    if not final_clips: return
    
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    # YouTube Upload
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
