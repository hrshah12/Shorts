import os, json, requests, re, random, asyncio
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
    "Indian Mythology": ["Sudarshana Chakra Secrets", "Hanuman Lifting Sanjeevani Mountain", "Mystery of Pushpaka Vimana", "How Brahmastra Was Described", "Ashwatthama Curse Explained"],
    "Human Biology": ["Speed of a Human Sneeze", "How Fast Your Brain Thinks", "Why Humans Dream", "How Memory Is Stored", "How Adrenaline Works"],
    "Space & Universe": ["What Happens Inside a Black Hole", "Can Time Stop", "Dark Matter Explained", "How Big Is the Universe", "What If the Sun Disappeared"],
    "Engineering & Technology": ["How GPS Works", "How Submarines Don’t Sink", "How Fighter Jets Turn", "How Elevators Don’t Fall", "How Nuclear Reactors Work"],
    "Mysteries & Unsolved": ["Bermuda Triangle Mystery", "Dyatlov Pass Incident", "Voynich Manuscript", "DB Cooper Case", "Nazca Lines Mystery"],
    "Psychology & Human Behavior": ["Why Humans Procrastinate", "Why We Get Déjà Vu", "Why We Fall in Love", "How Habits Form", "Why Fear Feels Real"]
}

# --- HELPERS ---
def get_creds():
    # DEBUG CHECK
    if not TOKEN_JSON_STR or len(TOKEN_JSON_STR.strip()) == 0:
        raise ValueError("CRITICAL: TOKEN_JSON secret is empty or not found in environment variables.")
    
    try:
        info = json.loads(TOKEN_JSON_STR)
        return Credentials.from_authorized_user_info(info)
    except json.JSONDecodeError as e:
        print(f"ERROR: TOKEN_JSON contains invalid JSON data: {e}")
        raise

def sanitize_title(t):
    t = re.sub(r'[^\w\s]', '', str(t))
    return t[:60]

def get_cf(mode, prompt):
    cache_key = re.sub(r'[\W_]+', '', prompt)[:30]
    os.makedirs("cache", exist_ok=True)
    ext = 'json' if mode == 'text' else 'png' if mode in ['image','thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"
    if os.path.exists(cache_path):
        try:
            if mode == 'text':
                with open(cache_path, 'r') as f: return json.load(f)
            else:
                with open(cache_path, 'rb') as f: return f.read()
        except: pass
    try:
        r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(prompt)}", timeout=120)
        if r.status_code == 200:
            data = r.json() if mode == 'text' else r.content
            with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
                if mode == 'text': json.dump(data, f)
                else: f.write(data)
            return data
    except Exception as e:
        print(f"CF API Error ({mode}):", e)
    return None

def get_weighted_topic(topic_pool):
    try:
        if os.path.exists("analytics.json"):
            with open("analytics.json", "r") as f: logs = json.load(f)
            counts = {cat: 0 for cat in topic_pool.keys()}
            for l in logs:
                cat = l.get("category")
                if cat in counts: counts[cat] += 1
            categories = list(topic_pool.keys())
            weights = [1 + counts[cat] for cat in categories]
            chosen_cat = random.choices(categories, weights=weights, k=1)[0]
        else:
            chosen_cat = random.choice(list(topic_pool.keys()))
        return chosen_cat, random.choice(topic_pool[chosen_cat])
    except:
        cat = random.choice(list(topic_pool.keys()))
        return cat, random.choice(topic_pool[cat])

# --- RENDERING ---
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

def create_subs(text, duration, highlights, b_idx, is_cta=False):
    highlights = highlights or []
    words = str(text).split()
    if not words: return ColorClip((W,H), color=(0,0,0)).set_duration(duration)
    w_dur = duration / len(words)
    clips = []
    SAFE_FONT = 'DejaVu-Sans-Bold'
    for i, word in enumerate(words):
        clean_word = word.lower().strip(",.!?")
        is_key = clean_word in [w.lower() for w in highlights]
        f_size = 140 if is_cta else (120 if is_key else 100)
        f_color = 'orange' if is_cta else ('yellow' if is_key else 'white')
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font=SAFE_FONT,
                        stroke_width=3, stroke_color='black', size=(W*0.8,None), method='caption')
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.65))
        scale_val = 1.3 if is_cta else 1.15
        txt = txt.fx(vfx.resize, lambda t: 1.0 + (scale_val-1.0)*(t/w_dur))
        clips.append(txt)
    return CompositeVideoClip(clips, size=(W,H))

def upload_to_yt(video_p, thumb_p, script):
    creds = get_creds()
    youtube = build("youtube", "v3", credentials=creds)
    
    insert_req = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": sanitize_title(script.get('title', 'Fact of the Day')),
                "description": script.get('description', ''),
                "tags": script.get('tags', '').split(",") if isinstance(script.get('tags'), str) else [],
                "categoryId": "27"
            },
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload(video_p, chunksize=-1, resumable=True)
    ).execute()
    
    if os.path.exists(thumb_p):
        youtube.thumbnails().set(videoId=insert_req['id'], media_body=MediaFileUpload(thumb_p)).execute()
    
    return insert_req['id']

async def start_factory():
    # PRE-FLIGHT CHECK
    if not TOKEN_JSON_STR:
        print("❌ ABORTING: TOKEN_JSON is missing. Check your GitHub Secrets.")
        return

    script, final_topic, final_category = None, None, None
    for _ in range(8):
        cat, sub_topic = get_weighted_topic(TOPIC_POOL)
        print(f"📡 Trying: {sub_topic} ({cat})")
        res = get_cf("text", sub_topic)
        if res:
            try:
                raw = res.get('response', res) if isinstance(res, dict) else res
                match = re.search(r"\{.*\}", str(raw), re.DOTALL)
                script = json.loads(match.group())
                if script and ('scenes' in script or 'script' in script):
                    final_topic = sub_topic
                    final_category = cat
                    break
            except: continue
    
    if not script: return print("❌ No script generated.")

    pref = "aggressive"
    try:
        if os.path.exists("analytics.json"):
            with open("analytics.json", "r") as f: logs = json.load(f)
            styles = [l.get("style") for l in logs if l.get("style")]
            if styles: pref = max(set(styles), key=styles.count)
    except: pass

    hooks = script.get('hooks', [{'text': 'Watch this!', 'style': 'aggressive'}])
    hook = next((h for h in hooks if h.get('style')==pref), hooks[0])
    
    final_clips = []
    scenes = script.get('scenes', script.get('script', []))
    beats = [{"text": hook.get('text', ''), "visuals":[hook.get('text', '')], "emotion":"shock"}]
    for s in scenes:
        beats.append({
            "text": s.get('text', s.get('dialogue', '')),
            "visuals": s.get('visuals', [final_topic]),
            "emotion": s.get('emotion', 'awe'),
            "keywords": s.get('keywords', [])
        })
    beats.append({"text": script.get('loop_cta', 'Follow for more!'), "visuals":[final_topic], "emotion":"mystery", "is_cta":True})

    for idx, beat in enumerate(beats):
        if not beat['text']: continue
        voice = get_cf("voice", beat['text'])
        if not voice: continue
        
        v_path = f"cache/v_{idx}.mp3"
        with open(v_path, "wb") as f: f.write(voice)
        audio = AudioFileClip(v_path)
        
        v_list = (beat.get("visuals",[final_topic])*5)[:max(2, int(audio.duration/2)+1)]
        clip_dur = audio.duration/len(v_list)
        scene_list = []
        
        for i, p in enumerate(v_list):
            img = get_cf("image", p)
            if not img: continue
            i_path = f"cache/i_{idx}_{i}.png"
            with open(i_path, "wb") as f: f.write(img)
            c = ImageClip(i_path).set_duration(clip_dur).resize(height=1920)
            c = apply_style(c, beat.get('emotion', 'awe'))
            if i==0 and beat.get('emotion')=="shock":
                c = apply_jitter(c) if random.random()>0.5 else apply_rgb_glitch(c)
            z = random.choice([1.15, 0.9])
            c = c.fx(vfx.resize, lambda t: 1.0 + (z-1.0)*(t/clip_dur))
            scene_list.append(c)
            
        if not scene_list: continue
        bv = concatenate_videoclips(scene_list).set_audio(audio)
        subs = create_subs(beat['text'], audio.duration, beat.get("keywords",[]), idx, beat.get("is_cta",False))
        final_clips.append(CompositeVideoClip([bv, subs]))

    if not final_clips: return print("❌ No clips created.")
    
    v = concatenate_videoclips(final_clips, method="compose")
    v = v.subclip(0, min(v.duration, 59.5))
    v.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    thumb_data = get_cf("thumbnail", script.get('thumb_prompt', final_topic))
    if thumb_data:
        with open("thumb.png","wb") as f: f.write(thumb_data)
        
    try:
        vid_id = upload_to_yt("out.mp4", "thumb.png", script)
        print(f"🚀 SUCCESS! Video uploaded: https://youtu.be/{vid_id}")
        log = {"topic": final_topic, "category": final_category, "style": hook.get('style'), "id": vid_id}
        logs = []
        if os.path.exists("analytics.json"):
            with open("analytics.json","r") as f:
                try: logs = json.load(f)
                except: pass
        logs.append(log)
        with open("analytics.json","w") as f: json.dump(logs, f, indent=2)
    except Exception as e:
        print(f"❌ Upload failed: {e}")
    
    v.close()
    for c in final_clips: c.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
