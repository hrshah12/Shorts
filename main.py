import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image, PIL.ImageDraw, PIL.ImageFont
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, resize, crop
from google.oauth2.credentials import Credentials 
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- PILLOW / MOVIEPY CONFIG ---
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

# --- FINAL VFX LAYERS ---

def apply_callout_label(clip, text, coords):
    """Draws a pulsing ring and a text label at the focus point."""
    w, h = clip.size
    tx, ty = int(coords[0] * w), int(coords[1] * h)
    
    # Create the Label Clip
    label = TextClip(text.upper(), fontsize=50, color='cyan', font='DejaVu-Sans-Bold',
                     bg_color='black', stroke_width=1, stroke_color='white')
    label = label.set_position((tx + 40, ty - 40)).set_duration(clip.duration).set_opacity(0.8)
    
    # Create the Pulsing Ring (Using a simple mask pulse)
    def ring_filter(gf, t):
        frame = gf(t).astype(float)
        Y, X = np.ogrid[:h, :w]
        dist = np.sqrt((X - tx)**2 + (Y - ty)**2)
        # Ring logic: radius between 30 and 45
        pulse_radius = 35 + 10 * np.sin(5 * t)
        ring_mask = (dist > pulse_radius - 3) & (dist < pulse_radius + 3)
        frame[ring_mask] = [0, 255, 255] # Cyan Ring
        return np.clip(frame, 0, 255).astype('uint8')
    
    return CompositeVideoClip([clip.fl(ring_filter), label])

def apply_stateful_zoom(clip, scene_idx, coords):
    """Inherits zoom levels to simulate a continuous inward camera movement."""
    w, h = clip.size
    # Stateful math: each scene starts 20% deeper than the last
    base_scale = 1.0 + (scene_idx * 0.25)
    
    tx, ty = int(coords[0] * w), int(coords[1] * h)
    cw, ch = int(w / base_scale), int(h / base_scale)
    x1 = max(0, min(w - cw, tx - cw // 2))
    y1 = max(0, min(h - ch, ty - ch // 2))
    
    focused = crop(clip, x1=x1, y1=y1, width=cw, height=ch).resize(height=H)
    # Continuous slow crawl
    return focused.fx(resize, lambda t: 1.0 + 0.1 * (t / clip.duration))

def apply_vector_flow(clip, direction='horizontal'):
    w, h = clip.size
    def flow_filter(gf, t):
        frame = gf(t).astype(float)
        mask = np.ones((h, w, 3))
        pos = int((t / clip.duration) * (w if direction != 'vertical' else h))
        band = 250
        if direction == 'vertical':
            mask[max(0, pos-band):min(h, pos+band), :, :] = 1.25
        else:
            mask[:, max(0, pos-band):min(w, pos+band), :] = 1.25
        return np.clip(frame * mask, 0, 255).astype('uint8')
    return clip.fl(flow_filter)

# --- VIRAL THUMBNAIL COMPOSITOR ---

def create_viral_thumbnail(img_data, title):
    """Generates high-CTR thumbnail with text shadow and border."""
    with open("temp_thumb.png", "wb") as f: f.write(img_data)
    img = PIL.Image.open("temp_thumb.png").convert("RGB")
    
    # Simple contrast punch
    from PIL import ImageEnhance
    img = ImageEnhance.Contrast(img).enhance(1.5)
    img = ImageEnhance.Color(img).enhance(1.2)
    
    draw = PIL.ImageDraw.Draw(img)
    # Draw Bold Yellow Header Box
    draw.rectangle([0, H//2 - 200, W, H//2 + 100], fill=(255, 215, 0))
    # Note: For text rendering, use local font files if available
    img.save("thumbnail_final.png")

# --- CORE ENGINE ---

def get_creds():
    raw = TOKEN_JSON_STR.strip().strip("'").strip('"')
    info = json.loads(base64.b64decode(raw)) if raw.startswith("eyJ") else json.loads(raw)
    return Credentials.from_authorized_user_info(info)

def get_cf(mode, prompt):
    os.makedirs("cache", exist_ok=True)
    cache_key = re.sub(r'[\W_]+', '', str(prompt))[:40]
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    if os.path.exists(cache_path):
        try: return json.load(open(cache_path)) if mode == 'text' else open(cache_path, 'rb').read()
        except: pass
    try:
        r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}", timeout=180)
        if r.status_code == 200:
            data = r.json() if mode == 'text' else r.content
            with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
                if mode == 'text': json.dump(data, f)
                else: f.write(data)
            return data
    except Exception as e: print(f"CF Error ({mode}):", e)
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
        clips.append(txt.fx(resize, lambda t: 1.0 + 0.15*(t/w_dur)))
    return CompositeVideoClip(clips, size=(W,H))

# --- FACTORY START ---

async def start_factory():
    # 1. Topic Choice
    topic = random.choice(["How a Jet Engine works", "How a Tsunami forms", "Mechanics of the Sudarshana Chakra"])
    res = get_cf("text", topic)
    try:
        raw = res.get('response', '') if isinstance(res, dict) else str(res)
        data = json.loads(re.search(r"\{.*\}", raw, re.DOTALL).group())
    except: return print("❌ Script Error")

    final_clips = []
    anchor_id = data.get('Anchor_ID', 'OBJ-X')
    
    # 2. Render Pipeline
    for idx, s in enumerate(data['scenes']):
        is_hook = (idx == 0)
        voice = get_cf("voice", s['narration'])
        img = get_cf("image", f"Object {anchor_id}: {s['visual_desc']}")
        if not voice or not img: continue
        
        v_p, i_p = f"cache/v_{idx}.mp3", f"cache/i_{idx}.png"
        with open(v_p, "wb") as f: f.write(voice)
        with open(i_p, "wb") as f: f.write(img)
        
        audio = AudioFileClip(v_p)
        c = ImageClip(i_p).set_duration(audio.duration)
        
        # --- ELITE VFX STACK ---
        c = apply_stateful_zoom(c, idx, coords=s.get('focus_coords', [0.5, 0.5]))
        c = apply_vector_flow(c, direction=s.get('flow_vec', 'horizontal'))
        c = apply_callout_label(c, s.get('target_part', 'Detail'), [0.5, 0.5])
        
        if is_hook:
            c = c.fl(lambda gf, t: lum_contrast(gf(t), lum=0, contrast=0.6 if t < 0.4 else 0))

        subs = create_subs(s['narration'], audio.duration, s.get('keywords', []), is_hook)
        
        # Audio Layering
        scene_audio = [audio]
        if os.path.exists("assets/whoosh.mp3"):
            scene_audio.append(AudioFileClip("assets/whoosh.mp3").volumex(0.2))
        if os.path.exists("assets/click.mp3"):
            scene_audio.append(AudioFileClip("assets/click.mp3").set_start(audio.duration-0.2).volumex(0.1))
            
        final_clips.append(CompositeVideoClip([c, subs]).set_audio(CompositeAudioClip(scene_audio)))

    if not final_clips: return
    
    # 3. Final Assembly
    v_final = concatenate_videoclips(final_clips, method="compose")
    if os.path.exists("assets/music.mp3"):
        bg = AudioFileClip("assets/music.mp3").volumex(0.08).fx(afx.audio_loop, duration=v_final.duration)
        v_final = v_final.set_audio(CompositeAudioClip([v_final.audio, bg]))

    v_final.write_videofile("out.mp4", fps=24, codec="libx264")

    # 4. Thumbnail & Upload
    thumb_raw = get_cf("thumbnail", data.get('thumb_desc', topic))
    if thumb_raw:
        create_viral_thumbnail(thumb_raw, data.get('viral_title', topic))

    try:
        yt = build("youtube", "v3", credentials=get_creds())
        yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": data.get('viral_title', topic), "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("🚀 FULL ENGINE PRODUCTION COMPLETE")
    except Exception as e: print(f"❌ Upload Error: {e}")

if __name__ == "__main__":
    asyncio.run(start_factory())
