import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image, PIL.ImageDraw
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, resize, crop
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- CONFIG & ENVIRONMENT ---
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
        pulse = 35 + 8 * np.sin(6 * t)
        ring = (dist > pulse - 3) & (dist < pulse + 3)
        frame[ring] = [0, 255, 255]
        return np.clip(frame, 0, 255).astype('uint8')
    
    label = TextClip(text.upper(), fontsize=45, color='cyan', font='DejaVu-Sans-Bold', bg_color='black')
    label = label.set_position((tx + 50, ty - 50)).set_duration(clip.duration).set_opacity(0.8)
    return CompositeVideoClip([clip.fl(ring_filter), label])

def apply_stateful_zoom(clip, scene_idx, coords):
    # Scene 1: 1.0x, Scene 2: 1.3x, Scene 3: 1.6x, Scene 4: 1.9x
    base_scale = 1.0 + (scene_idx * 0.3)
    tx, ty = int(coords[0] * W), int(coords[1] * H)
    cw, ch = int(W / base_scale), int(H / base_scale)
    x1 = max(0, min(W - cw, tx - cw // 2))
    y1 = max(0, min(H - ch, ty - ch // 2))
    focused = crop(clip, x1=x1, y1=y1, width=cw, height=ch).resize(height=H)
    return focused.fx(resize, lambda t: 1.0 + 0.1 * (t / clip.duration))

def apply_vector_flow(clip, direction='horizontal'):
    def flow_filter(gf, t):
        frame = gf(t).astype(float)
        mask = np.ones((H, W, 3))
        pos = int((t / clip.duration) * (W if direction == 'horizontal' else H))
        band = 300
        if direction == 'vertical':
            mask[max(0, pos-band):min(H, pos+band), :, :] = 1.3
        else:
            mask[:, max(0, pos-band):min(W, pos+band), :] = 1.3
        return np.clip(frame * mask, 0, 255).astype('uint8')
    return clip.fl(flow_filter)

# --- CORE UTILITIES ---

def get_creds():
    raw = TOKEN_JSON_STR.strip().strip("'").strip('"')
    info = json.loads(base64.b64decode(raw)) if raw.startswith("eyJ") else json.loads(raw)
    return Credentials.from_authorized_user_info(info)

def clean_json_string(raw_str):
    """Strips markdown and finds the first valid JSON block."""
    # Remove markdown code blocks
    clean = re.sub(r"```json|```", "", raw_str)
    # Extract everything between first { and last }
    match = re.search(r"\{.*\}", clean, re.DOTALL)
    return match.group(0) if match else None

def get_cf(mode, prompt):
    os.makedirs("cache", exist_ok=True)
    cache_key = re.sub(r'[\W_]+', '', str(prompt))[:40]
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    
    if os.path.exists(cache_path):
        if mode == 'text': 
            with open(cache_path, 'r') as f: return json.load(f)
        with open(cache_path, 'rb') as f: return f.read()

    r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}", timeout=180)
    if r.status_code == 200:
        data = r.json() if mode == 'text' else r.content
        with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
            if mode == 'text': json.dump(data, f)
            else: f.write(data)
        return data
    return None

def create_subs(text, duration, highlights, is_hook=False):
    words = str(text).split()
    w_dur = duration / len(words)
    clips = []
    for i, word in enumerate(words):
        is_key = any(h.lower() in word.lower() for h in (highlights or []))
        f_size = 150 if (is_hook and is_key) else 125 if is_hook else 110
        f_color = '#FFFF00' if is_hook else '#00FF00' if is_key else 'white'
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font='DejaVu-Sans-Bold',
                        stroke_width=3, stroke_color='black', method='caption', size=(W*0.8, None))
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.72))
        clips.append(txt.fx(resize, lambda t: 1.0 + 0.15*(t/w_dur)))
    return CompositeVideoClip(clips, size=(W,H))

# --- MAIN PRODUCTION ---

async def start_factory():
    topic = random.choice(["How a Jet Engine works", "How a Tsunami forms", "Mechanics of the Sudarshana Chakra"])
    print(f"🎬 Starting Production: {topic}")
    
    res = get_cf("text", topic)
    if not res: return print("❌ CF Worker Timeout")

    try:
        # Check if worker returned a nested 'response' field
        raw_content = res.get('response', '') if isinstance(res, dict) else str(res)
        json_str = clean_json_string(raw_content)
        if not json_str: raise ValueError("JSON block not found in response")
        data = json.loads(json_str)
    except Exception as e:
        print(f"❌ Script Parsing Error: {e}\nRaw Content: {res}")
        return

    final_clips = []
    anchor_id = data.get('Anchor_ID', 'OBJ-1')
    
    for idx, s in enumerate(data['scenes']):
        is_hook = (idx == 0)
        voice = get_cf("voice", s['narration'])
        # Anchor Lock
        img_prompt = f"Object {anchor_id}: {s['visual_desc']}"
        img = get_cf("image", img_prompt)
        
        if not voice or not img: continue
        
        v_p, i_p = f"cache/v_{idx}.mp3", f"cache/i_{idx}.png"
        with open(v_p, "wb") as f: f.write(voice)
        with open(i_p, "wb") as f: f.write(img)
        
        audio = AudioFileClip(v_p)
        c = ImageClip(i_p).set_duration(audio.duration)
        
        # VFX PIPELINE
        c = apply_stateful_zoom(c, idx, coords=s.get('focus_coords', [0.5, 0.5]))
        c = apply_vector_flow(c, direction=s.get('flow_vec', 'horizontal'))
        c = apply_callout_label(c, s.get('target_part', 'Detail'), s.get('focus_coords', [0.5, 0.5]))
        
        if is_hook:
            c = c.fl(lambda gf, t: lum_contrast(gf(t), lum=0, contrast=0.5 if t < 0.4 else 0))

        subs = create_subs(s['narration'], audio.duration, s.get('keywords', []), is_hook)
        
        scene_audio = [audio]
        if os.path.exists("assets/whoosh.mp3"):
            scene_audio.append(AudioFileClip("assets/whoosh.mp3").volumex(0.2))
            
        final_clips.append(CompositeVideoClip([c, subs]).set_audio(CompositeAudioClip(scene_audio)))

    if not final_clips: return
    
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final.write_videofile("out.mp4", fps=24, codec="libx264")

    # Upload
    try:
        yt = build("youtube", "v3", credentials=get_creds())
        yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": data.get('viral_title', topic), "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("🚀 PRODUCTION SUCCESS")
    except Exception as e: print(f"❌ Upload Error: {e}")

if __name__ == "__main__":
    asyncio.run(start_factory())
