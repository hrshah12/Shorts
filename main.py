import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, colorx
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- PILLOW COMPATIBILITY FIX ---
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

# --- CONFIG ---
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

TOPIC_POOL = {
    "Indian Mythology": ["Sudarshana Chakra Secrets", "Hanuman Lifting Sanjeevani Mountain", "Mystery of Pushpaka Vimana"],
    "Human Biology": ["Speed of a Human Sneeze", "How Fast Your Brain Thinks", "Why Humans Dream"],
    "Space & Universe": ["What Happens Inside a Black Hole", "Can Time Stop", "Dark Matter Explained"],
    "Engineering": ["How GPS Works", "How Submarines Don’t Sink", "How Fighter Jets Turn"],
    "Mysteries": ["Bermuda Triangle Mystery", "Dyatlov Pass Incident", "Voynich Manuscript"],
    "Psychology": ["Why Humans Procrastinate", "Why We Get Déjà Vu", "How Habits Form"]
}

# --- HELPERS ---
def get_creds():
    if not TOKEN_JSON_STR:
        raise ValueError("TOKEN_JSON secret is EMPTY.")
    try:
        raw_val = TOKEN_JSON_STR.strip().strip("'").strip('"')
        info = json.loads(base64.b64decode(raw_val)) if raw_val.startswith("eyJ") else json.loads(raw_val)
        return Credentials.from_authorized_user_info(info)
    except Exception as e:
        print(f"❌ AUTH ERROR: {e}")
        raise

def sanitize_title(t):
    return re.sub(r'[^\w\s]', '', str(t))[:60]

def get_cf(mode, prompt):
    os.makedirs("cache", exist_ok=True)
    cache_key = re.sub(r'[\W_]+', '', prompt)[:30]
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    if os.path.exists(cache_path):
        try:
            return json.load(open(cache_path)) if mode == 'text' else open(cache_path, 'rb').read()
        except: pass
    try:
        r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(prompt)}", timeout=120)
        if r.status_code == 200:
            data = r.json() if mode == 'text' else r.content
            with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
                if mode == 'text': json.dump(data, f)
                else: f.write(data)
            return data
    except Exception as e: print(f"CF Error ({mode}):", e)
    return None

# --- PATTERN INTERRUPTS & STYLE ---
def apply_rgb_glitch(clip):
    def glitch(get_frame, t):
        frame = get_frame(t).copy()
        if 0.1 < t < 0.25:
            frame[:, :, 0] = np.roll(frame[:, :, 0], 15, axis=1)
            frame[:, :, 2] = np.roll(frame[:, :, 2], -15, axis=1)
        return frame
    return clip.fl(glitch)

def apply_jitter(clip):
    def shake(get_frame, t):
        f = get_frame(t)
        return np.roll(np.roll(f, random.randint(-8,8), axis=1), random.randint(-8,8), axis=0)
    return clip.fl(shake)

def apply_style(clip, emotion):
    if emotion == "shock": return lum_contrast(clip, lum=10, contrast=0.5).fx(colorx, 1.3)
    if emotion in ["mystery","horror"]: return lum_contrast(clip, lum=-30, contrast=0.4)
    if emotion in ["awe","inspiration"]: return lum_contrast(clip, lum=5, contrast=0.2).fx(colorx, 1.4)
    return clip

# --- VIRAL SUBTITLES ---
def create_subs(text, duration, highlights, is_cta=False):
    highlights = highlights or []
    words = str(text).split()
    if not words: return ColorClip((W,H), color=(0,0,0), duration=duration)
    w_dur = duration / len(words)
    clips = []
    for i, word in enumerate(words):
        clean_word = word.lower().strip(",.!?")
        is_key = clean_word in [w.lower() for w in highlights]
        f_size = 140 if is_cta else (125 if is_key else 105)
        f_color = 'orange' if is_cta else ('yellow' if is_key else 'white')
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font='DejaVu-Sans-Bold',
                        stroke_width=3, stroke_color='black', size=(W*0.8,None), method='caption')
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.65))
        scale_val = 1.25 if is_key or is_cta else 1.1
        txt = txt.fx(vfx.resize, lambda t: 1.0 + (scale_val-1.0)*(t/w_dur))
        clips.append(txt)
    return CompositeVideoClip(clips, size=(W,H))

def upload_to_yt(video_p, thumb_p, script):
    creds = get_creds()
    youtube = build("youtube", "v3", credentials=creds)
    req = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {"title": sanitize_title(script.get('title', 'Daily Discovery')), "description": script.get('description', ''), "categoryId": "27"},
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload(video_p, chunksize=-1, resumable=True)
    ).execute()
    if os.path.exists(thumb_p):
        youtube.thumbnails().set(videoId=req['id'], media_body=MediaFileUpload(thumb_p)).execute()
    return req['id']

async def start_factory():
    # 1. ANALYTICS STYLE PREFERENCE
    pref_style = "aggressive"
    if os.path.exists("analytics.json"):
        try:
            with open("analytics.json", "r") as f:
                logs = json.load(f)
                styles = [l.get("style") for l in logs if l.get("style")]
                if styles: pref_style = max(set(styles), key=styles.count)
        except: pass

    # 2. SCRIPT GENERATION
    script, final_topic, final_cat = None, None, None
    for _ in range(8):
        cat = random.choice(list(TOPIC_POOL.keys()))
        topic = random.choice(TOPIC_POOL[cat])
        res = get_cf("text", topic)
        if res:
            try:
                raw = res.get('response', res) if isinstance(res, dict) else res
                match = re.search(r"\{.*\}", str(raw), re.DOTALL)
                script = json.loads(match.group())
                final_topic, final_cat = topic, cat
                break
            except: continue
    if not script: return print("❌ Script Fail")

    # 3. BEATS ASSEMBLY (Hook -> Content -> Loop CTA)
    hooks = script.get('hooks', [{'text': 'Stop Scrolling!', 'style': 'aggressive'}])
    hook = next((h for h in hooks if h.get('style')==pref_style), hooks[0])
    
    beats = []
    beats.append({"text": hook['text'], "visuals": [hook['text']], "emotion": "shock"})
    for s in script.get('scenes', script.get('script', [])):
        beats.append({"text": s.get('text', ''), "visuals": s.get('visuals', [final_topic]), 
                      "emotion": s.get('emotion', 'awe'), "keywords": s.get('keywords', [])})
    beats.append({"text": script.get('loop_cta', 'Follow for more!'), "visuals": [final_topic], "emotion": "mystery", "is_cta": True})

    # 4. RENDERING PIPELINE
    final_clips = []
    for idx, beat in enumerate(beats):
        voice_data = get_cf("voice", beat['text'])
        if not voice_data: continue
        v_path = f"cache/v_{idx}.mp3"
        with open(v_path, "wb") as f: f.write(voice_data)
        audio = AudioFileClip(v_path)
        
        # Micro-cuts: 1.6s interval for fast retention
        v_list = (beat['visuals'] * 3)[:max(2, int(audio.duration/1.6)+1)]
        clip_dur = audio.duration / len(v_list)
        scene_clips = []
        for i, prompt in enumerate(v_list):
            img_data = get_cf("image", prompt)
            if not img_data: continue
            i_path = f"cache/i_{idx}_{i}.png"
            with open(i_path, "wb") as f: f.write(img_data)
            
            c = ImageClip(i_path).set_duration(clip_dur).resize(height=1920)
            c = apply_style(c, beat['emotion'])
            
            # --- RESTORED PATTERN INTERRUPT (Hook Only) ---
            if idx == 0 and i == 0:
                c = apply_jitter(c) if random.random() > 0.5 else apply_rgb_glitch(c)
            
            # Ken Burns Zoom Effect
            z = random.choice([1.15, 0.9])
            c = c.fx(vfx.resize, lambda t: 1.0 + (z-1.0)*(t/clip_dur))
            scene_clips.append(c)
            
        if not scene_clips: continue
        combined_v = concatenate_videoclips(scene_clips).set_audio(audio)
        subs = create_subs(beat['text'], audio.duration, beat.get('keywords', []), beat.get('is_cta'))
        final_clips.append(CompositeVideoClip([combined_v, subs]))

    # 5. EXPORT
    if not final_clips: return print("❌ No clips")
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final = v_final.subclip(0, min(v_final.duration, 59.5))
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    thumb = get_cf("thumbnail", final_topic)
    if thumb: open("thumb.png", "wb").write(thumb)

    # 6. UPLOAD & LOGGING
    try:
        vid_id = upload_to_yt("out.mp4", "thumb.png", script)
        print(f"🚀 SUCCESS: {vid_id}")
        log = {"topic": final_topic, "category": final_cat, "style": hook['style'], "id": vid_id}
        current_logs = []
        if os.path.exists("analytics.json"):
            try: current_logs = json.load(open("analytics.json"))
            except: pass
        current_logs.append(log)
        json.dump(current_logs, open("analytics.json", "w"), indent=2)
    except Exception as e: print(f"Upload Error: {e}")

    # 7. CLEANUP
    v_final.close()
    for c in final_clips: c.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
