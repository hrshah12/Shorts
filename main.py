import os, json, requests, re, random, asyncio, base64
import numpy as np
import PIL.Image
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, colorx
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
    cache_key = re.sub(r'[\W_]+', '', prompt)[:30]
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    if os.path.exists(cache_path):
        try: return json.load(open(cache_path)) if mode == 'text' else open(cache_path, 'rb').read()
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

# --- VISUAL FX ---
def apply_glitch(clip, mode="jitter"):
    if mode == "jitter":
        return clip.fl(lambda gf, t: np.roll(np.roll(gf(t), random.randint(-10,10), axis=1), random.randint(-10,10), axis=0))
    return clip.fl(lambda gf, t: (np.roll(gf(t), 15, axis=1) if 0.1<t<0.2 else gf(t)))

def create_subs(text, duration, highlights, is_cta=False):
    words = str(text).split()
    if not words: return ColorClip((W,H), color=(0,0,0), duration=duration)
    w_dur = duration / len(words)
    clips = []
    for i, word in enumerate(words):
        is_key = word.lower().strip(",.!?") in [w.lower() for w in (highlights or [])]
        f_size, f_color = (145, 'orange') if is_cta else (130, 'yellow') if is_key else (110, 'white')
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font='DejaVu-Sans-Bold',
                        stroke_width=3, stroke_color='black', size=(W*0.8,None), method='caption')
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.65))
        # Retention Pulse
        p = 1.3 if is_key or is_cta else 1.15
        txt = txt.fx(vfx.resize, lambda t: 1.0 + (p-1.0)*(t/w_dur))
        clips.append(txt)
    return CompositeVideoClip(clips, size=(W,H))

async def start_factory():
    # 1. ANALYTICS & SCRIPT (Improved Parsing)
    pref_style = "aggressive"
    if os.path.exists("analytics.json"):
        try:
            logs = json.load(open("analytics.json"))
            if isinstance(logs, list):
                styles = [l.get("style") for l in logs if l.get("style")]
                if styles: pref_style = max(set(styles), key=styles.count)
        except: pass

    script, final_topic, final_cat = None, None, None
    for _ in range(10):
        cat = random.choice(list(TOPIC_POOL.keys()))
        topic = random.choice(TOPIC_POOL[cat])
        res = get_cf("text", topic)
        if res:
            try:
                # Robust extraction: look for scenes, script, or content keys
                raw = res.get('response', res) if isinstance(res, dict) else res
                match = re.search(r"\{.*\}", str(raw), re.DOTALL)
                s = json.loads(match.group())
                content = s.get('scenes', s.get('script', s.get('content', [])))
                if len(content) > 2: # Ensure we have actual scenes
                    script, final_topic, final_cat = s, topic, cat
                    break
            except: continue
    
    if not script: return print("❌ No valid script found.")

    # 2. BEATS (Hook -> Body -> Loop)
    hooks = script.get('hooks', [{'text': 'LISTEN UP!', 'style': 'aggressive'}])
    hook = next((h for h in hooks if h.get('style')==pref_style), hooks[0])
    
    beats = []
    # Hook
    beats.append({"text": hook['text'], "visuals": [hook['text']], "emotion": "shock", "type": "hook"})
    # Content (Body)
    content = script.get('scenes', script.get('script', script.get('content', [])))
    for s in content:
        beats.append({"text": s.get('text', s.get('dialogue', '')), 
                      "visuals": s.get('visuals', [final_topic]), 
                      "emotion": s.get('emotion', 'awe'), "keywords": s.get('keywords', [])})
    # Loop CTA
    beats.append({"text": script.get('loop_cta', 'Follow for more!'), "visuals": [final_topic], "emotion": "mystery", "is_cta": True})

    # 3. RENDER
    final_clips = []
    for idx, beat in enumerate(beats):
        voice = get_cf("voice", beat['text'])
        if not voice: continue
        v_p = f"cache/v_{idx}.mp3"
        open(v_p, "wb").write(voice)
        audio = AudioFileClip(v_p)
        
        # Force micro-cuts: Every 1.5 seconds max
        v_list = (beat['visuals'] * 5)[:max(2, int(audio.duration/1.5)+1)]
        clip_dur = audio.duration / len(v_list)
        scene_clips = []
        for i, prompt in enumerate(v_list):
            img = get_cf("image", f"{prompt}, cinematic, 8k, highly detailed")
            if not img: continue
            i_p = f"cache/i_{idx}_{i}.png"
            open(i_p, "wb").write(img)
            
            c = ImageClip(i_p).set_duration(clip_dur).resize(height=1920)
            if idx == 0 and i == 0: c = apply_glitch(c) # Pattern Interrupt
            
            # Ken Burns / Pattern Disrupt
            z = random.choice([1.2, 0.8])
            c = c.fx(vfx.resize, lambda t: 1.0 + (z-1.0)*(t/clip_dur))
            scene_clips.append(c)
            
        if not scene_clips: continue
        combined = concatenate_videoclips(scene_clips).set_audio(audio)
        subs = create_subs(beat['text'], audio.duration, beat.get('keywords', []), beat.get('is_cta'))
        final_clips.append(CompositeVideoClip([combined, subs]))

    # 4. EXPORT & VALIDATE
    if len(final_clips) < 3: return print("❌ Video too short, aborting upload.")
    
    v_final = concatenate_videoclips(final_clips, method="compose")
    v_final = v_final.subclip(0, min(v_final.duration, 59.5))
    v_final.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    # 5. UPLOAD
    creds = get_creds()
    youtube = build("youtube", "v3", credentials=creds)
    yt_res = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {"title": sanitize_title(script.get('title', final_topic)), "description": "#shorts #discovery", "categoryId": "27"},
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload("out.mp4", chunksize=-1, resumable=True)
    ).execute()
    
    print(f"🚀 SUCCESS: {yt_res['id']}")

    # 6. LOGGING & CLEANUP
    log = {"topic": final_topic, "style": hook['style'], "id": yt_res['id']}
    curr = []
    if os.path.exists("analytics.json"):
        try:
            raw_log = json.load(open("analytics.json"))
            curr = raw_log if isinstance(raw_log, list) else [raw_log]
        except: pass
    curr.append(log)
    json.dump(curr, open("analytics.json", "w"), indent=2)

    v_final.close()
    for c in final_clips: c.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
