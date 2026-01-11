import os, json, requests, re, random, asyncio, base64, time
import numpy as np
from PIL import Image, ImageDraw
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
    base_scale = 1.0 + (scene_idx * 0.45)
    tx, ty = int(coords[0] * W), int(coords[1] * H)
    cw, ch = int(W / base_scale), int(H / base_scale)
    x1 = max(0, min(W - cw, tx - cw // 2))
    y1 = max(0, min(H - ch, ty - ch // 2))
    focused = crop(clip, x1=x1, y1=y1, width=cw, height=ch).resize(height=H)
    return focused.fx(resize, lambda t: 1.0 + 0.15 * (t / clip.duration))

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
                    raise ValueError("Not a valid PNG")
                return r.json() if mode == 'text' else r.content
            
            # If 429 (Rate Limit), wait longer
            wait = (attempt + 1) * 15 
            print(f"   ⚠️ Worker busy ({r.status_code}). Retrying in {wait}s...")
            time.sleep(wait)
        except Exception as e:
            print(f"   ⚠️ Attempt {attempt+1} failed: {e}")
            time.sleep(5)
    return None

def create_fallback_image(text):
    """Creates a dark technical placeholder if AI generation fails."""
    img = Image.new('RGB', (W, H), color=(10, 20, 30))
    d = ImageDraw.Draw(img)
    d.text((W//2 - 100, H//2), f"LOADING: {text[:20]}...", fill=(0, 255, 255))
    return np.array(img)

# --- PRODUCTION ---

async def start_factory():
    topic = random.choice(["Jet Engine Ignition", "Plasma Confinement", "SpaceX Raptor Engine"])
    print(f"🎬 PRODUCTION: {topic}")

    meta = clean_json_extract(get_cf("text", topic, scene_idx="meta"))
    if not meta: return print("❌ Meta Failure")
    
    traits = meta.get('anchor_traits', 'technical components')
    final_clips = []
    
    for idx in range(1, 5):
        print(f"   Processing Scene {idx}/4...")
        s = clean_json_extract(get_cf("text", topic, scene_idx=idx, traits=traits))
        if not s: continue
        
        # Staggered requests to avoid Cloudflare 429s
        voice_data = get_cf("voice", s.get('nar', ''))
        time.sleep(2) 
        img_data = get_cf("image", f"Object {meta.get('id', 'OBJ')}, {traits}, {s.get('vis', '')}")
        
        # Audio is critical, Image has fallback
        if not voice_data: continue
        
        v_path = f"v_{idx}.mp3"
        with open(v_path, "wb") as f: f.write(voice_data)
        
        if img_data:
            with open(f"i_{idx}.png", "wb") as f: f.write(img_data)
            img_array = np.array(Image.open(f"i_{idx}.png").convert("RGB"))
        else:
            print(f"   ⚠️ Using Fallback for Scene {idx}")
            img_array = create_fallback_image(s.get('vis', 'System Component'))
        
        audio = AudioFileClip(v_path)
        c = ImageClip(img_array).set_duration(audio.duration)
        
        c = apply_stateful_zoom(c, idx-1, coords=s.get('foc', [0.5, 0.5]))
        c = apply_callout_label(c, s.get('part', 'DETAIL'), s.get('foc', [0.5, 0.5]))
        
        if idx == 1:
            c = c.fl(lambda gf, t: lum_contrast(gf(t), 0, 0.6 if t < 0.4 else 0))

        # Dynamic Subtitles
        words = str(s.get('nar', '')).split()
        w_dur = audio.duration / len(words)
        word_clips = []
        for i, word in enumerate(words):
            is_key = any(k.lower() in word.lower() for k in s.get('keys', []))
            txt = TextClip(word.upper(), fontsize=130 if is_key else 110, 
                           color='yellow' if is_key else 'white', font='DejaVu-Sans-Bold',
                           method='caption', size=(W*0.8, None))
            txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.75))
            word_clips.append(txt.fx(resize, lambda t: 1.0 + 0.1*(t/w_dur)))
        
        final_clips.append(CompositeVideoClip([c] + word_clips, size=(W,H)).set_audio(audio))
        time.sleep(5) # Cooldown between scenes

    if not final_clips: return
    
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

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
