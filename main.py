import os, json, requests, re, random, asyncio
import numpy as np
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, colorx
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# --- HEADLESS & MEMORY CONFIG ---
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

# --- CORE HELPERS ---
def get_creds():
    return Credentials.from_authorized_user_info(json.loads(TOKEN_JSON_STR))

def sanitize_title(t):
    t = re.sub(r'[^\w\s]', '', t)
    return t[:60]

def get_cf(mode, prompt):
    cache_key = re.sub(r'[\W_]+', '', prompt)[:30]
    os.makedirs("cache", exist_ok=True)
    ext = 'json' if mode == 'text' else 'png' if mode in ['image', 'thumbnail'] else 'mp3'
    cache_path = f"cache/{mode}_{cache_key}.{ext}"

    if os.path.exists(cache_path):
        with open(cache_path, 'r' if mode == 'text' else 'rb') as f:
            return json.load(f) if mode == 'text' else f.read()

    try:
        r = requests.get(f"{CF_URL}/?mode={mode}&prompt={requests.utils.quote(prompt)}", timeout=95)
        if r.status_code == 200:
            data = r.json() if mode == 'text' else r.content
            with open(cache_path, 'w' if mode == 'text' else 'wb') as f:
                if mode == 'text': json.dump(data, f)
                else: f.write(data)
            return data
    except Exception as e:
        print(f"CF Error: {e}")
        return None
    return None

# --- VISUAL FX ---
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
        return np.roll(np.roll(f, random.randint(-8, 8), axis=1), random.randint(-8, 8), axis=0)
    return clip.fl(shake)

def apply_style(clip, emotion):
    if emotion == "shock": return lum_contrast(clip, lum=10, contrast=0.5).fx(colorx, 1.3)
    if emotion in ["mystery", "horror"]: return lum_contrast(clip, lum=-30, contrast=0.4)
    if emotion in ["awe", "inspiration"]: return lum_contrast(clip, lum=5, contrast=0.2).fx(colorx, 1.4)
    return clip

# --- SUBTITLE ENGINE ---
def create_subs(text, duration, highlights, b_idx, is_cta=False):
    highlights = highlights or []
    words = text.split()
    if not words: return ColorClip((W,H), color=(0,0,0)).set_duration(duration)
    
    w_dur = duration / len(words)
    clips = []
    SAFE_FONT = 'DejaVu-Sans-Bold'

    for i, word in enumerate(words):
        is_key = word.lower().strip(",.!?") in [w.lower() for w in highlights]
        f_size = 140 if is_cta else (120 if is_key else 100)
        f_color = 'orange' if is_cta else ('yellow' if is_key else 'white')
        
        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font=SAFE_FONT, 
                       stroke_width=3, stroke_color='black', size=(W*0.8, None), method='caption')
        txt = txt.set_start(i * w_dur).set_duration(w_dur).set_position(('center', H*0.65))
        
        scale = 1.3 if is_cta else 1.15
        txt = txt.fx(vfx.resize, lambda t: 1.0 + (scale-1.0) * (t/w_dur))
        clips.append(txt)
    return CompositeVideoClip(clips)

# --- UPLOAD ---
def upload_to_yt(video_p, thumb_p, script):
    youtube = build("youtube", "v3", credentials=get_creds())
    insert_req = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": sanitize_title(script['title']),
                "description": script['description'],
                "tags": script['tags'].split(","),
                "categoryId": "27"
            },
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload(video_p, chunksize=-1, resumable=True)
    ).execute()
    
    youtube.thumbnails().set(videoId=insert_req['id'], media_body=MediaFileUpload(thumb_p)).execute()
    return insert_req['id']

# --- PIPELINE ---
async def start_factory():
    TOPIC_POOL = {
    "Indian Mythology": [
        "Sudarshana Chakra Secrets",
        "Hanuman Lifting the Sanjeevani Mountain",
        "Mystery of Pushpaka Vimana",
        "How Brahmastra Was Described",
        "Narayanastra Explained",
        "Ashwatthama's Curse"
    ],
    "Human Biology": [
        "Speed of a Human Sneeze",
        "How Fast Your Brain Thinks",
        "Why Humans Dream",
        "How Memory Is Stored",
        "Pain vs Fear in the Brain",
        "How Adrenaline Works"
    ],
    "Space & Universe": [
        "What Happens Inside a Black Hole",
        "Can Time Stop",
        "Dark Matter Explained",
        "How Big Is the Universe",
        "What Is a Wormhole",
        "What If the Sun Disappeared"
    ],
    "Engineering & Technology": [
        "How GPS Works",
        "How Submarines Don’t Sink",
        "How Fighter Jets Turn",
        "How Elevators Don’t Fall",
        "How Skyscrapers Handle Earthquakes",
        "How Nuclear Reactors Work"
    ],
    "Mysteries & Unsolved": [
        "Bermuda Triangle Mystery",
        "Dyatlov Pass Incident",
        "Voynich Manuscript",
        "DB Cooper Case",
        "Nazca Lines Mystery",
        "Gobekli Tepe"
    ],
    "Psychology & Human Behavior": [
        "Why Humans Procrastinate",
        "Why We Get Déjà Vu",
        "Why We Fall in Love",
        "How Habits Form",
        "Why Fear Feels Real",
        "Why We Like Horror"
    ]
}
    
    script, final_topic = None, None
    for topic in random.sample(TOPIC_POOL, len(TOPIC_POOL)):
        res = get_cf("text", topic)
        if res:
            script_raw = res.get('response') if 'response' in res else res
            if isinstance(script_raw, str):
                script = json.loads(re.search(r"\{.*\}", script_raw, re.DOTALL).group())
            else:
                script = script_raw
            final_topic = topic; break
    
    if not script: return print("❌ No script generated.")

    try:
        with open("analytics.json", "r") as f: logs = json.load(f)
        styles = [l.get('style') for l in logs]
        pref = max(set(styles), key=styles.count) if styles else 'aggressive'
    except: pref = 'aggressive'

    hook = next((h for h in script['hooks'] if h['style'] == pref), script['hooks'][0])
    final_clips = []
    beats = [{"text": hook['text'], "visuals": [hook['text']], "emotion": "shock", "sfx": "boom"}] + script['scenes']
    beats.append({"text": script['loop_cta'], "visuals": [final_topic], "emotion": "mystery", "is_cta": True, "sfx": "glitch"})

    for idx, beat in enumerate(beats):
        voice_data = get_cf("voice", beat['text'])
        if not voice_data: continue
        
        with open(f"cache/v_{idx}.mp3", "wb") as f: f.write(voice_data)
        audio = AudioFileClip(f"cache/v_{idx}.mp3")
        
        num_v = max(2, int(audio.duration / 2) + 1)
        v_list = (beat.get('visuals', [final_topic]) * 5)[:num_v]
        cut = audio.duration / num_v
        
        scene_list = []
        for i, prompt in enumerate(v_list):
            img_data = get_cf("image", prompt)
            if not img_data: continue
            
            with open(f"cache/i_{idx}_{i}.png", "wb") as f: f.write(img_data)
            c = ImageClip(f"cache/i_{idx}_{i}.png").set_duration(cut).resize(height=1920)
            c = apply_style(c, beat['emotion'])
            
            if i == 0 and beat['emotion'] == 'shock': 
                c = apply_jitter(c) if random.random() > 0.5 else apply_rgb_glitch(c)
            
            z = random.choice([1.2, 0.85])
            c = c.fx(vfx.resize, lambda t: 1.0 + (z-1.0) * (t/cut))
            scene_list.append(c)

        bv = concatenate_videoclips(scene_list).set_audio(audio)
        sfx_f = f"{beat.get('sfx', 'whoosh')}.mp3"
        if os.path.exists(sfx_f):
            s_audio = AudioFileClip(sfx_f).volumex(0.4)
            bv = bv.set_audio(CompositeAudioClip([bv.audio, s_audio]))
            
        final_clips.append(CompositeVideoClip([bv, create_subs(beat['text'], audio.duration, beat.get('keywords', []), idx, beat.get('is_cta', False))]))

    v = concatenate_videoclips(final_clips, method="compose")
    v = v.subclip(0, min(v.duration, 58)) # Shorts rule protection
    
    v.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    thumb_data = get_cf("thumbnail", script['thumb_prompt'])
    if thumb_data:
        with open("thumb.png", "wb") as f: f.write(thumb_data)
    
    try:
        vid_id = upload_to_yt("out.mp4", "thumb.png", script)
        log = {"topic": final_topic, "style": hook['style'], "id": vid_id}
        with open("analytics.json", "r+") as f:
            d = json.load(f); d.append(log); f.seek(0); json.dump(d, f)
    except Exception as e: print(f"Upload fail: {e}")

    # Memory Safety
    v.close()
    for c in final_clips: c.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
