import os, json, requests, re, random, asyncio, base64
import numpy as np
from PIL import Image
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

def get_cf(mode, prompt, scene_idx=None, traits=None):
    url = f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}"
    if scene_idx: url += f"&scene_idx={scene_idx}"
    if traits: url += f"&traits={requests.utils.quote(traits)}"
    
    try:
        r = requests.get(url, timeout=120)
        if r.status_code != 200:
            print(f"   ⚠️ Worker Error ({r.status_code}): {r.text[:100]}")
            return None
        return r.json() if mode == 'text' else r.content
    except Exception as e:
        print(f"   ⚠️ Request Failed: {e}")
        return None

def is_valid_png(data):
    """Checks if the first 8 bytes match the PNG signature."""
    return data[:8] == b'\x89PNG\r\n\x1a\n'

# --- PRODUCTION ---

async def start_factory():
    topic = random.choice(["Fusion Reactor Core", "Quantum Processor", "Jet Engine Ignition"])
    print(f"🎬 PRODUCTION: {topic}")

    meta = clean_json_extract(get_cf("text", topic, scene_idx="meta"))
    if not meta: return print("❌ Meta Failure")
    
    traits = meta.get('anchor_traits', 'technical components')
    final_clips = []
    
    for idx in range(1, 5):
        print(f"   Building Scene {idx}/4...")
        s = clean_json_extract(get_cf("text", topic, scene_idx=idx, traits=traits))
        if not s: continue
        
        voice_data = get_cf("voice", s.get('nar', ''))
        img_data = get_cf("image", f"Object {meta.get('id', 'OBJ')}, {traits}, {s.get('vis', '')}")
        
        if not voice_data or not img_data:
            print(f"   ⚠️ Skipping scene {idx}: Missing Assets")
            continue

        if not is_valid_png(img_data):
            print(f"   ⚠️ Skipping scene {idx}: Invalid PNG data received. (AI likely throttled)")
            continue
        
        v_path, i_path = f"v_{idx}.mp3", f"i_{idx}.png"
        with open(v_path, "wb") as f: f.write(voice_data)
        with open(i_path, "wb") as f: f.write(img_data)
        
        pil_img = Image.open(i_path).convert("RGB")
        img_array = np.array(pil_img)
        
        audio = AudioFileClip(v_path)
        c = ImageClip(img_array).set_duration(audio.duration)
        
        c = apply_stateful_zoom(c, idx-1, coords=s.get('foc', [0.5, 0.5]))
        c = apply_callout_label(c, s.get('part', 'DETAIL'), s.get('foc', [0.5, 0.5]))
        
        if idx == 1:
            c = c.fl(lambda gf, t: lum_contrast(gf(t), 0, 0.6 if t < 0.4 else 0))

        # Words Rendering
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

    if not final_clips: 
        print("❌ No scenes generated. Shutting down.")
        return
    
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
