import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image
from moviepy.editor import *
from moviepy.editor import vfx  # ✅ FIXED: vfx Import
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- PILLOW FIX ---
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

# --- CONFIG ---
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

if not CF_URL:
    raise ValueError("CF_WORKER_URL is missing from environment variables.")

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
    if not TOKEN_JSON_STR: raise ValueError("TOKEN_JSON EMPTY")
    try:
        raw = TOKEN_JSON_STR.strip().strip("'").strip('"')
        info = json.loads(base64.b64decode(raw)) if raw.startswith("eyJ") else json.loads(raw)
        return Credentials.from_authorized_user_info(info)
    except Exception as e: print(f"Auth Error: {e}"); raise

def get_cf(mode, prompt):
    os.makedirs("cache", exist_ok=True)
    cache_key = re.sub(r'[\W_]+', '', str(prompt))[:30]
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    if os.path.exists(cache_path):
        try: return json.load(open(cache_path)) if mode == 'text' else open(cache_path, 'rb').read()
        except: pass
    try:
        r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(str(prompt))}", timeout=120)
        if r.status_code == 200:
            data = r.json() if mode == 'text' else r.content
            with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
                if mode == 'text': json.dump(data, f)
                else: f.write(data)
            return data
    except Exception as e: print(f"CF Error ({mode}):", e)
    return None

# --- VISUAL FX ---
def apply_glitch(clip):
    return clip.fl(lambda gf, t: np.roll(gf(t), 15, axis=1) if 0.1 < t < 0.25 else gf(t))

def apply_style(clip, emotion):
    if emotion == "shock": return lum_contrast(clip, lum=10, contrast=0.5).fx(colorx, 1.3)
    if emotion in ["mystery","horror"]: return lum_contrast(clip, lum=-30, contrast=0.4)
    return clip

def create_subs(text, duration, highlights, is_cta=False):
    words = str(text).split()
    if not words: return ColorClip((W,H), color=(0,0,0), duration=duration)
    w_dur = duration / len(words)
    clips = []
    for i, word in enumerate(words):
        clean = word.lower().strip(",.!?")
        is_key = clean in [w.lower() for w in (highlights or [])]
        f_size, f_color = (145, 'orange') if is_cta else (125, 'yellow') if is_key else (105, 'white')
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font='DejaVu-Sans-Bold',
                        stroke_width=3, stroke_color='black', size=(W*0.8,None), method='caption')
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.65))
        p = 1.25 if is_key or is_cta else 1.1
        txt = txt.fx(vfx.resize, lambda t: 1.0 + (p-1.0)*(t/w_dur))
        clips.append(txt)
    return CompositeVideoClip(clips, size=(W,H))

async def start_factory():
    # 1. RESTORED ANALYTICS LEARNING
    pref_style = "aggressive"
    if os.path.exists("analytics.json"):
        try:
            with open("analytics.json", "r") as f:
                data = json.load(f)
                logs = data if isinstance(data, list) else []
                styles = [l.get("style") for l in logs if l.get("style")]
                if styles: pref_style = max(set(styles), key=styles.count)
        except: pass

    # 2. SCRIPT LOADING
    script, final_topic, final_cat = None, None, None
    for _ in range(10):
        cat = random.choice(list(TOPIC_POOL.keys()))
        topic = random.choice(TOPIC_POOL[cat])
        res = get_cf("text", topic)
        if not res: continue
        
        try:
            raw = res.get('response', res) if isinstance(res, dict) else res
            match = re.search(r"\{.*\}", str(raw), re.DOTALL)
            if not match: continue # ✅ FIXED: Safety Check
            
            data = json.loads(match.group())
            if "scenes" in data and len(data["scenes"]) >= 2:
                script, final_topic, final_cat = data, topic, cat
                break
        except: continue
    
    if not script: return print("❌ Script Error")

    # 3. BEATS ASSEMBLY
    hooks = script.get('hooks', [{"text": "LOOK AT THIS", "style": "aggressive"}])
    hook = next((h for h in hooks if h.get('style') == pref_style), hooks[0])
    
    beats = []
    # Hook
    beats.append({"text": hook.get('text'), "visuals": [hook.get('text')], "emotion": "shock"})
    # Content Scenes
    for s in script["scenes"]:
        beats.append({
            "text": s.get('narration'),
            "visuals": [s.get('narration')], # ✅ FIXED: Iterable Visuals
            "emotion": s.get('emotion', 'awe'),
            "keywords": s.get('keywords', [])
        })
    # Loop CTA
    beats.append({"text": script.get('loop_cta'), "visuals": [final_topic], "emotion": "mystery", "is_cta": True})

    # 4. RENDER PIPELINE
    final_clips = []
    for idx, beat in enumerate(beats):
        voice = get_cf("voice", beat['text'])
        # Taking the first visual from the list for now
        img_data = get_cf("image", beat['visuals'][0])
        if not voice or not img_data: continue
        
        v_p, i_p = f"cache/v_{idx}.mp3", f"cache/i_{idx}.png"
        with open(v_p, "wb") as f: f.write(voice) # ✅ FIXED: Safe File Handle
        with open(i_p, "wb") as f: f.write(img_data)
        
        audio = AudioFileClip(v_p)
        c = ImageClip(i_p).set_duration(audio.duration).resize(height=1920)
        c = apply_style(c, beat['emotion'])
        if idx == 0: c = apply_glitch(c)
        
        # Ken Burns Effect
        z = 1.15 if random.random() > 0.5 else 0.85
        c = c.fx(vfx.resize, lambda t: 1.0 + (z-1.0)*(t/audio.duration))
        
        combined = CompositeVideoClip([c, create_subs(beat['text'], audio.duration, beat.get('keywords'), beat.get('is_cta'))])
        final_clips.append(combined.set_audio(audio))

    # 5. EXPORT & UPLOAD logic
    if not final_clips: return print("❌ No clips rendered")
    v = concatenate_videoclips(final_clips, method="compose")
    v = v.subclip(0, min(v.duration, 59.5))
    v.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    # Generate Thumbnail
    thumb_prompt = script.get('thumb_prompt', final_topic)
    thumb_data = get_cf("thumbnail", thumb_prompt)
    if thumb_data:
        with open("thumb.png", "wb") as f: f.write(thumb_data)
    
    try:
        creds = get_creds()
        yt = build("youtube", "v3", credentials=creds)
        res = yt.videos().insert(
            part="snippet,status",
            body={
                "snippet": {"title": script.get('title', final_topic), "description": script.get('description', ''), "categoryId": "27"},
                "status": {"privacyStatus": "public"}
            },
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        
        # ✅ RESTORED: Thumbnail Upload
        if os.path.exists("thumb.png"):
            try:
                yt.thumbnails().set(videoId=res['id'], media_body=MediaFileUpload("thumb.png")).execute()
            except: pass
            
        print(f"🚀 SUCCESS: {res['id']}")
        
        # Log for Learning
        log = {"topic": final_topic, "style": hook.get('style', 'aggressive'), "id": res['id']}
        curr = []
        if os.path.exists("analytics.json"):
            try:
                with open("analytics.json", "r") as f:
                    content = json.load(f)
                    curr = content if isinstance(content, list) else [content]
            except: pass
        curr.append(log)
        with open("analytics.json", "w") as f: json.dump(curr, f, indent=2)

    except Exception as e: print(f"❌ Upload Error: {e}")

    # 6. CLEANUP
    v.close()
    for c in final_clips: c.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
