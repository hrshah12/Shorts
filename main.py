import os, json, requests, re, random, asyncio
import numpy as np
from moviepy.editor import *
from moviepy.video.fx.all import lum_contrast, colorx
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

# ------------------ CONFIG ------------------
os.environ["IMAGEIO_FFMPEG_EXE"] = "ffmpeg"
W, H = 1080, 1920
CF_URL = os.getenv("CF_WORKER_URL")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON")

# ------------------ TOPIC POOL ------------------
TOPIC_POOL = {
    "Indian Mythology": [
        "Sudarshana Chakra Secrets",
        "Hanuman Lifting Sanjeevani Mountain",
        "Mystery of Pushpaka Vimana",
        "How Brahmastra Was Described",
        "Ashwatthama Curse Explained"
    ],
    "Human Biology": [
        "Speed of a Human Sneeze",
        "How Fast Your Brain Thinks",
        "Why Humans Dream",
        "How Memory Is Stored",
        "How Adrenaline Works"
    ],
    "Space & Universe": [
        "What Happens Inside a Black Hole",
        "Can Time Stop",
        "Dark Matter Explained",
        "How Big Is the Universe",
        "What If the Sun Disappeared"
    ],
    "Engineering & Technology": [
        "How GPS Works",
        "How Submarines Don’t Sink",
        "How Fighter Jets Turn",
        "How Elevators Don’t Fall",
        "How Nuclear Reactors Work"
    ],
    "Mysteries & Unsolved": [
        "Bermuda Triangle Mystery",
        "Dyatlov Pass Incident",
        "Voynich Manuscript",
        "DB Cooper Case",
        "Nazca Lines Mystery"
    ],
    "Psychology & Human Behavior": [
        "Why Humans Procrastinate",
        "Why We Get Déjà Vu",
        "Why We Fall in Love",
        "How Habits Form",
        "Why Fear Feels Real"
    ]
}

# ------------------ HELPERS ------------------
def get_creds():
    return Credentials.from_authorized_user_info(json.loads(TOKEN_JSON_STR))

def sanitize_title(t):
    # Removes emojis and special chars for YouTube API compliance
    t = re.sub(r'[^\w\s]', '', t)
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

# ------------------ LEARNING ------------------
def get_weighted_topic(topic_pool):
    try:
        logs = []
        if os.path.exists("analytics.json"):
            with open("analytics.json", "r") as f:
                logs = json.load(f)

        counts = {}
        for l in logs:
            cat = l.get("category")
            if cat:
                counts[cat] = counts.get(cat, 0) + 1

        categories = list(topic_pool.keys())
        # Give higher weight to categories that perform well (simple count-based weighting)
        weights = [1 + counts.get(cat, 0) for cat in categories]

        chosen_cat = random.choices(categories, weights=weights, k=1)[0]
        chosen_topic = random.choice(topic_pool[chosen_cat])
        return chosen_cat, chosen_topic
    except:
        cat = random.choice(list(topic_pool.keys()))
        return cat, random.choice(topic_pool[cat])

# ------------------ FX & STYLING ------------------
def apply_rgb_glitch(clip):
    def glitch(get_frame, t):
        frame = get_frame(t).copy()
        if 0.1 < t < 0.25: # Quick momentary glitch
            frame[:, :, 0] = np.roll(frame[:, :, 0], 15, axis=1) # Shift Red
            frame[:, :, 2] = np.roll(frame[:, :, 2], -15, axis=1) # Shift Blue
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

# ------------------ SUBTITLES ------------------
def create_subs(text, duration, highlights, b_idx, is_cta=False):
    highlights = highlights or []
    words = text.split()
    if not words:
        return ColorClip((W,H), color=(0,0,0)).set_duration(duration)

    w_dur = duration / len(words)
    clips = []
    SAFE_FONT = 'DejaVu-Sans-Bold' # Standard on most Linux/Docker images

    for i, word in enumerate(words):
        clean_word = word.lower().strip(",.!?")
        is_key = clean_word in [w.lower() for w in highlights]
        
        f_size = 140 if is_cta else (120 if is_key else 100)
        f_color = 'orange' if is_cta else ('yellow' if is_key else 'white')

        txt = TextClip(word.upper(), fontsize=f_size, color=f_color, font=SAFE_FONT,
                        stroke_width=3, stroke_color='black', size=(W*0.8,None), method='caption')
        txt = txt.set_start(i*w_dur).set_duration(w_dur).set_position(('center', H*0.65))

        # Dynamic Scale Pop
        scale_val = 1.3 if is_cta else 1.15
        txt = txt.fx(vfx.resize, lambda t: 1.0 + (scale_val-1.0)*(t/w_dur))
        clips.append(txt)

    return CompositeVideoClip(clips, size=(W, H))

# ------------------ YOUTUBE UPLOAD ------------------
def upload_to_yt(video_p, thumb_p, script):
    youtube = build("youtube", "v3", credentials=get_creds())
    insert_req = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": sanitize_title(script['title']),
                "description": script['description'],
                "tags": script['tags'].split(","),
                "categoryId": "27" # Education
            },
            "status": {"privacyStatus": "public"}
        },
        media_body=MediaFileUpload(video_p, chunksize=-1, resumable=True)
    ).execute()

    youtube.thumbnails().set(
        videoId=insert_req['id'],
        media_body=MediaFileUpload(thumb_p)
    ).execute()

    return insert_req['id']

# ------------------ CORE PIPELINE ------------------
async def start_factory():
    script, final_topic, final_category = None, None, None

    # Step 1: Script Generation with Retries
    for _ in range(8):
        cat, sub_topic = get_weighted_topic(TOPIC_POOL)
        print(f"📡 Attempting Topic: {sub_topic} ({cat})")

        res = get_cf("text", sub_topic)
        if res:
            try:
                raw = res.get('response') if 'response' in res else res
                if isinstance(raw, str):
                    match = re.search(r"\{.*\}", raw, re.DOTALL)
                    script = json.loads(match.group())
                else:
                    script = raw

                if script and 'scenes' in script:
                    final_topic = sub_topic
                    final_category = cat
                    break
            except Exception as e:
                print(f"Parsing error: {e}")
                continue

    if not script:
        return print("❌ Pipeline Terminated: Failed to generate script.")

    # Step 2: Hook Preference Learning
    try:
        pref = "aggressive"
        if os.path.exists("analytics.json"):
            with open("analytics.json", "r") as f:
                logs = json.load(f)
            styles = [l.get("style") for l in logs if l.get("style")]
            if styles:
                pref = max(set(styles), key=styles.count)
    except: pass

    hook = next((h for h in script['hooks'] if h['style']==pref), script['hooks'][0])

    # Step 3: Build Video Beats
    final_clips = []
    beats = [{"text": hook['text'], "visuals":[hook['text']], "emotion":"shock", "sfx":"boom"}] + script['scenes']
    beats.append({"text": script['loop_cta'], "visuals":[final_topic], "emotion":"mystery", "is_cta":True, "sfx":"glitch"})

    for idx, beat in enumerate(beats):
        voice = get_cf("voice", beat['text'])
        if not voice: continue

        v_path = f"cache/v_{idx}.mp3"
        with open(v_path, "wb") as f: f.write(voice)
        audio = AudioFileClip(v_path)

        # Multi-visual logic for each scene
        num_v = max(2, int(audio.duration/2)+1)
        v_list = (beat.get("visuals",[final_topic])*5)[:num_v]
        clip_dur = audio.duration/num_v

        scene_list = []
        for i, p in enumerate(v_list):
            img = get_cf("image", p)
            if not img: continue

            i_path = f"cache/i_{idx}_{i}.png"
            with open(i_path, "wb") as f: f.write(img)

            c = ImageClip(i_path).set_duration(clip_dur).resize(height=1920)
            c = apply_style(c, beat['emotion'])

            # Visual Hook: Random Glitch/Jitter on start
            if i==0 and beat['emotion']=="shock":
                c = apply_jitter(c) if random.random()>0.5 else apply_rgb_glitch(c)

            # Zoom In/Out FX
            z = random.choice([1.15, 0.9])
            c = c.fx(vfx.resize, lambda t: 1.0 + (z-1.0)*(t/clip_dur))
            scene_list.append(c)

        if not scene_list: 
            audio.close()
            continue

        bv = concatenate_videoclips(scene_list).set_audio(audio)

        # Overlay SFX if local file exists
        sfx_f = f"{beat.get('sfx','whoosh')}.mp3"
        if os.path.exists(sfx_f):
            s_audio = AudioFileClip(sfx_f).volumex(0.4)
            bv = bv.set_audio(CompositeAudioClip([bv.audio, s_audio]))

        subs = create_subs(beat['text'], audio.duration, beat.get("keywords",[]), idx, beat.get("is_cta",False))
        final_clips.append(CompositeVideoClip([bv, subs]))

    # Step 4: Final Rendering
    v = concatenate_videoclips(final_clips, method="compose")
    v = v.subclip(0, min(v.duration, 59.5)) # Safety cap for Shorts
    v.write_videofile("out.mp4", fps=24, codec="libx264", audio_codec="aac", threads=4)

    # Step 5: Thumbnail & Upload
    thumb = get_cf("thumbnail", script.get('thumb_prompt', final_topic))
    if thumb:
        with open("thumb.png","wb") as f: f.write(thumb)

    try:
        vid_id = upload_to_yt("out.mp4", "thumb.png", script)
        # Update analytics
        log_entry = {"topic": final_topic, "category": final_category, "style": hook['style'], "id": vid_id}
        
        existing_logs = []
        if os.path.exists("analytics.json"):
            with open("analytics.json","r") as f:
                try: existing_logs = json.load(f)
                except: pass
        
        existing_logs.append(log_entry)
        with open("analytics.json","w") as f:
            json.dump(existing_logs, f, indent=2)
            
        print(f"🚀 Success! Video ID: {vid_id}")
    except Exception as e:
        print("❌ Upload failed:", e)

    # Step 6: Memory Cleanup
    v.close()
    for c in final_clips: c.close()

if __name__ == "__main__":
    asyncio.run(start_factory())
