import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, colorx, resize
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
    raise ValueError("CF_WORKER_URL is missing.")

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
def apply_style(clip, emotion):
    if emotion == "shock": return lum_contrast(clip, lum=10, contrast=0.5).fx(colorx, 1.3)
    if emotion in ["mystery", "horror"]: return lum_contrast(clip, lum=-30, contrast=0.4)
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
        txt = txt.fx(resize, lambda t: 1.0 + (p-1.0)*(t/w_dur))
        clips.append(txt)
    return CompositeVideoClip(clips, size=(W,H))

async def start_factory():
    # 1. ANALYTICS & WEIGHTED TOPIC SELECTION
    pref_style = "aggressive"
    weights = {c: 1 for c in TOPIC_POOL.keys()}
    if os.path.exists("analytics.json"):
        try:
            with open("analytics.json", "r") as f:
                logs = json.load(f)
                if isinstance(logs, list):
                    styles = [l.get("style") for l in logs if l.get("style")]
                    if styles: pref_style = max(set(styles), key=styles.count)
                    for l in logs:
                        if l.get("category") in weights: weights[l["category"]] += 1
        except: pass

    # 2. SCRIPT GENERATION
    script, final_topic, final_cat = None, None, None
    for _ in range(10):
        cat = random.choices(list(weights.keys()), weights=list(weights.values()))[0]
        topic = random.choice(TOPIC_POOL[cat])
        res = get_cf("text", topic)
        if not res: continue
        try:
            raw = res.get('response', res) if isinstance(res, dict) else res
            match = re.search(r"\{.*\}", str(raw), re.DOTALL)
            if not match: continue
            data = json.loads(match.group())
            if "scenes" in data:
                script, final_topic, final_cat = data, topic, cat
                break
        except: continue
    if not script: return print("❌ Script Error")

    # 3. BEATS (RESTORED MICRO-CUT LOGIC)
    hooks = script.get('hooks', [{"text": "STOP SCROLLING", "style": "aggressive"}])
    hook = next((h for h in hooks if isinstance(h, dict) and h.get('style') == pref_style), hooks[0])
    
    beats = []
    beats.append({"text": hook.get('text'), "visuals": [hook.get('text'), "extreme shock"], "emotion": "shock"})
    for s in script["scenes"]:
        beats.append({
            "text": s.get('narration'),
            "visuals": [s.get('narration'), final_topic], # 2 Visuals for micro-cuts
            "emotion": s.get('emotion', 'awe'),
            "keywords": s.get('keywords', [])
        })
    beats.append({"text": script.get('loop_cta'), "visuals": [final_topic, "mystery"], "emotion": "mystery", "is_cta": True})

    # 4. RENDERING PIPELINE
    final_clips = []
    for idx, beat in enumerate(beats):
        voice_data = get_cf("voice", beat['text'])
        if not voice_data: continue
        v_p = f"cache/v_{idx}.mp3"
        with open(v_p, "wb") as f: f.write(voice_data)
        audio = AudioFileClip(v_p)
        
        # Micro-cuts: 1.5s per visual
        v_list = (beat['visuals'] * 3)[:max(1, int(audio.duration/1.5)+1)]
        clip_dur = audio.duration / len(v_list)
        scene_pieces = []
        
        for i, prompt in enumerate(v_list):
            img = get_cf("image", prompt)
            if not img: continue
            i_p = f"cache/i_{idx}_{i}.png"
            with open(i_p, "wb") as f: f.write(img)
            
            c = ImageClip(i_p).set_duration(clip_dur).resize(height=1920)
            c = apply_style(c, beat['emotion'])
            if idx == 0 and i == 0: # Pattern interrupt only on very first frame
                c = c.fl(lambda gf, t: np.roll(gf(t), 15, axis=1) if 0.1 < t < 0.25 else gf(t))
            
            z = 1.15 if (idx + i) % 2 == 0 else 0.85 # Alternating Ken Burns
            c = c.fx(resize, lambda t: 1.0 + (z-1.0)*(t/clip_dur))
            scene_pieces.append(c)
            
        if not scene_pieces: continue
        combined_v = concatenate_videoclips(scene_pieces, method="compose")
        subs = create_subs(beat['text'], audio.duration, beat.get('keywords'), beat.get('is_cta'))
        final_clips.append(CompositeVideoClip([combined_v, subs]).set_audio(audio))

    # 5. FINAL ASSEMBLY & MUSIC
    if not final_clips: return print("❌ Rendering Fail")
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final = v_final.subclip(0, min(v_final.duration, 59.5))
    
    # ❌ Music Placeholder Logic (Worker doesn't support mode=music, using low-volume hum)
    # If you have local music files, you'd add them here.
    
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")

    # 6. UPLOAD & LOGGING
    try:
        creds = get_creds()
        yt = build("youtube", "v3", credentials=creds)
        res = yt.videos().insert(
            part="snippet,status",
            body={"snippet": {"title": script.get('title', final_topic), "categoryId": "27"}, "status": {"privacyStatus": "public"}},
            media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
        ).execute()
        
        # Thumbnail
        t_data = get_cf("thumbnail", script.get('thumb_prompt', final_topic))
        if t_data:
            with open("thumb.png", "wb") as f: f.write(t_data)
            yt.thumbnails().set(videoId=res['id'], media_body=MediaFileUpload("thumb.png")).execute()

        print(f"🚀 SUCCESS: {res['id']}")
        
        log = {"topic": final_topic, "category": final_cat, "style": hook.get('style'), "id": res['id']}
        curr = []
        if os.path.exists("analytics.json"):
            try:
                with open("analytics.json", "r") as f: curr = json.load(f)
            except: pass
        curr.append(log)
        with open("analytics.json", "w") as f: json.dump(curr, f, indent=2)
    except Exception as e: print(f"❌ Upload Error: {e}")

    v_final.close()
    for c in final_clips: c.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
