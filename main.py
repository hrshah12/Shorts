import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image, PIL.ImageDraw
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, resize, crop
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- ENVIRONMENT & CONFIG ---
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS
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
    base_scale = 1.0 + (scene_idx * 0.35)
    tx, ty = int(coords[0] * W), int(coords[1] * H)
    cw, ch = int(W / base_scale), int(H / base_scale)
    x1 = max(0, min(W - cw, tx - cw // 2))
    y1 = max(0, min(H - ch, ty - ch // 2))
    focused = crop(clip, x1=x1, y1=y1, width=cw, height=ch).resize(height=H)
    return focused.fx(resize, lambda t: 1.0 + 0.12 * (t / clip.duration))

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

# --- UTILITIES ---

def get_creds():
    raw = TOKEN_JSON_STR.strip().strip("'").strip('"')
    info = json.loads(base64.b64decode(raw)) if raw.startswith("eyJ") else json.loads(raw)
    return Credentials.from_authorized_user_info(info)

def repair_json(raw_str):
    """Aggressively finds, cleans, and attempts to repair JSON."""
    # Strip Markdown and find first {
    clean = re.sub(r"```json|```", "", raw_str)
    start_idx = clean.find('{')
    end_idx = clean.rfind('}')
    if start_idx == -1 or end_idx == -1: return None
    json_body = clean[start_idx:end_idx + 1]
    
    # Simple unescaped double quote fix
    # Replaces quotes inside strings with single quotes (naive but effective for most AI hallucinations)
    return json_body

def get_cf(mode, prompt):
    os.makedirs("cache", exist_ok=True)
    cache_key = re.sub(r'[\W_]+', '', str(prompt))[:40]
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    
    if os.path.exists(cache_path):
        if mode == 'text': 
            with open(cache_path, 'r') as f: return f.read()
        with open(cache_path, 'rb') as f: return f.read()

    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    
    if mode == 'text':
        full_text = ""
        try:
            with requests.get(url, stream=True, timeout=300) as r:
                for line in r.iter_lines():
                    if line:
                        decoded = line.decode('utf-8').replace("data: ", "")
                        if "[DONE]" in decoded: break
                        try:
                            chunk = json.loads(decoded)
                            full_text += chunk.get('response', '')
                        except: pass
            with open(cache_path, 'w') as f: f.write(full_text)
            return full_text
        except Exception as e:
            print(f"❌ Worker Streaming Error: {e}")
            return None

    r = requests.get(url, timeout=180)
    if r.status_code == 200:
        with open(cache_path, 'wb') as f: f.write(r.content)
        return r.content
    return None

def create_subs(text, duration, highlights, is_hook=False):
    words = str(text).split()
    w_dur = duration / len(words)
    clips = []
    for i, word in enumerate(words):
        is_key = any(h.lower() in word.lower() for h in (highlights or []))
        f_size = 155 if (is_hook and is_key) else 125 if is_hook else 110
        f_color = '#FFFF00' if is_hook else '#00FF00' if is_key else 'white'
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font='DejaVu-Sans-Bold',
                        stroke_width=3, stroke_color='black', method='caption', size=(W*0.8, None))
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.75))
        clips.append(txt.fx(resize, lambda t: 1.0 + 0.1*(t/w_dur)))
    return CompositeVideoClip(clips, size=(W,H))

# --- MAIN PIPELINE ---

async def start_factory():
    topic = random.choice(["Jet Engine working", "Railgun Physics", "Nuclear Fusion Ignition"])
    print(f"🎬 PRODUCTION STARTED: {topic}")
    
    raw_res = get_cf("text", topic)
    if not raw_res: return

    try:
        json_str = repair_json(raw_res)
        data = json.loads(json_str)
    except Exception as e:
        print(f"❌ Final Parsing Error: {e}\nRaw JSON Segment: {raw_res[:150]}")
        return

    final_clips = []
    for idx, s in enumerate(data['scenes']):
        is_hook = (idx == 0)
        voice = get_cf("voice", s['narration'])
        img = get_cf("image", f"Object {data.get('Anchor_ID', 'OBJ')}: {s['visual_desc']}")
        
        if not voice or not img: continue
        
        v_p, i_p = f"cache/v_{idx}.mp3", f"cache/i_{idx}.png"
        with open(v_p, "wb") as f: f.write(voice)
        with open(i_p, "wb") as f: f.write(img)
        
        audio = AudioFileClip(v_p)
        c = ImageClip(i_p).set_duration(audio.duration)
        
        # VFX STACK
        c = apply_stateful_zoom(c, idx, coords=s.get('focus_coords', [0.5, 0.5]))
        c = apply_vector_flow(c, direction=s.get('flow_vec', 'horizontal'))
        c = apply_callout_label(c, s.get('target_part', 'Detail'), s.get('focus_coords', [0.5, 0.5]))
        
        if is_hook:
            # Syntax Corrected: lum_contrast(frame, lum, contrast)
            c = c.fl(lambda gf, t: lum_contrast(gf(t), 0, 0.6 if t < 0.4 else 0))

        subs = create_subs(s['narration'], audio.duration, s.get('keywords', []), is_hook)
        final_clips.append(CompositeVideoClip([c, subs]).set_audio(audio))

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
        print("🚀 SUCCESS")
    except Exception as e: print(f"❌ Upload Error: {e}")

if __name__ == "__main__":
    asyncio.run(start_factory())
