import os, json, asyncio, random, requests, numpy as np, re, math
import base64, pickle
from google import genai
from PIL import Image, ImageDraw, ImageFont
from moviepy.editor import (
    ImageClip, AudioFileClip, VideoClip,
    concatenate_videoclips, CompositeVideoClip, vfx
)
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

# ================= CONFIG =================
VIDEO_SIZE = (1080, 1920)
FPS = 30
BITRATE = "10M"
MAX_DURATION = 58.0
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
PIXABAY_KEY = os.getenv("PIXABAY_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

client = genai.Client(api_key=GEMINI_KEY)
PEXELS_HEADERS = {"Authorization": PEXELS_KEY} if PEXELS_KEY else {}

# ================= MEMORY =================
EMBED_FILE = "used_embeddings.json"
IMAGE_FILE = "used_images.json"

def load_json(p, d):
    if not os.path.exists(p): return d
    return json.load(open(p))

def save_json(p, d):
    json.dump(d, open(p,"w"))

# ================= SEMANTIC DEDUP =================
def embed_text(text):
    res = client.models.embed_content(
        model="models/embedding-001",
        contents=text
    )
    return res.embeddings[0].values

def cosine(a,b):
    return sum(x*y for x,y in zip(a,b)) / (math.sqrt(sum(x*x for x in a))*math.sqrt(sum(y*y for y in b))+1e-8)

def is_duplicate(text, th=0.88):
    used = load_json(EMBED_FILE, [])
    v = embed_text(text)
    for u in used:
        if cosine(v,u) > th:
            return True
    used.append(v)
    save_json(EMBED_FILE, used[-300:])
    return False

# ================= TEXT =================
def clean(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"\[[^\]]+\]", "", t)
    return re.sub(r"\s+"," ",t).strip()

# ================= IMAGE =================
def fetch_image(q):
    used = set(load_json(IMAGE_FILE, []))
    try:
        r = requests.get("https://api.pexels.com/v1/search",
            headers=PEXELS_HEADERS,
            params={"query":q,"per_page":20,"orientation":"portrait"},timeout=10)
        for p in r.json().get("photos",[]):
            pid=f"pexels_{p['id']}"
            if pid not in used:
                used.add(pid); save_json(IMAGE_FILE,list(used))
                return requests.get(p["src"]["large2x"]).content
    except: pass

    img = Image.new("RGB", VIDEO_SIZE, (10,10,10))
    return np.array(img).tobytes()

# ================= VOICE =================
async def voice(text,out):
    text = clean(text).replace(". ", ".\n")
    tts = edge_tts.Communicate(text,"en-US-GuyNeural",rate="+16%",pitch="-4Hz")
    await tts.save(out)

# ================= SUBTITLES =================
def subtitle(text,d):
    words = clean(text).split()
    def frame(t):
        img = Image.new("RGB", VIDEO_SIZE, (0,0,0))
        d2 = ImageDraw.Draw(img)
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",90)
        i = min(int(t/d*len(words)),len(words)-1)
        w = words[i].upper()
        b = d2.textbbox((0,0),w,font=f)
        x=(VIDEO_SIZE[0]-(b[2]-b[0]))//2
        y=VIDEO_SIZE[1]//2
        d2.text((x+5,y+5),w,font=f,fill=(20,20,20))
        d2.text((x,y),w,font=f,fill=(255,255,255))
        return np.array(img)
    return VideoClip(frame,duration=d).fx(vfx.mask_color,[0,0,0])

# ================= SCENES =================
def get_scenes(topic):
    txt = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Give 6 factual documentary narration lines about {topic}. One sentence each."
    ).text
    lines = [clean(l) for l in txt.split("\n") if len(l.strip())>15]
    return lines[:6]

# ================= MAIN =================
async def run():
    topic=None
    for _ in range(10):
        t = client.models.generate_content(
            model="gemini-2.0-flash",
            contents="Give ONE real historical, scientific, or engineering topic."
        ).text.strip()
        if not is_duplicate(t.lower()):
            topic=t; break
    if not topic: raise RuntimeError("Topic exhausted")

    scenes = get_scenes(topic)
    clips=[]

    for i,s in enumerate(scenes):
        ap=f"scene_{i}.mp3"
        await voice(s,ap)
        audio=AudioFileClip(ap)
        if audio.duration < 0.4:
            continue

        raw = fetch_image(s)
        ip="img.png"; open(ip,"wb").write(raw)
        base = ImageClip(ip).set_duration(audio.duration)
        subs = subtitle(s,audio.duration).set_duration(audio.duration)

        clip = CompositeVideoClip([base,subs]).set_audio(audio)
        clips.append(clip)

    if len(clips) < 2:
        raise RuntimeError("❌ Not enough valid clips")

    video = concatenate_videoclips(clips,method="compose")
    video = video.subclip(0,min(video.duration,MAX_DURATION))

    out="shorts_final.mp4"
    video.write_videofile(out,fps=FPS,bitrate=BITRATE)

    yt = build("youtube","v3",credentials=pickle.loads(base64.b64decode(TOKEN_JSON)))
    yt.videos().insert(
        part="snippet,status",
        body={
            "snippet":{"title":"🧠 "+topic,"description":"#shorts #education","categoryId":"28"},
            "status":{"privacyStatus":"public"}
        },
        media_body=MediaFileUpload(out,resumable=True)
    ).execute()

    print("🚀 UPLOADED:", topic)

if __name__=="__main__":
    asyncio.run(run())
