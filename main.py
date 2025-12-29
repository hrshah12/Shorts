import os, json, re, asyncio, cv2, numpy as np, requests, base64, pickle, random
import nest_asyncio
from google import genai
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
from moviepy.editor import VideoClip, AudioFileClip, ImageClip, concatenate_videoclips, CompositeVideoClip, CompositeAudioClip
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
import edge_tts

nest_asyncio.apply()

# --- 1. VIRAL CONFIG ---
TOPIC_POOL = [
    {"topic": "Human Body Anomalies", "keywords": "anatomy, biological, medical, nature"},
    {"topic": "Impossible Ancient Architecture", "keywords": "ancient ruins, archaeology, historical, megalith"},
    {"topic": "Deep Sea Mysteries", "keywords": "underwater, ocean floor, deep sea, marine"},
    {"topic": "Future Megastructures", "keywords": "sci-fi, space station, futuristic, technology"},
    {"topic": "Evidence of Alien Civilizations", "keywords": "ufo, deep space, telescope, cosmos"}
]

# --- 2. ASSET ENGINE (Visual Accuracy Fix) ---
def get_viral_image(topic_obj, query):
    try:
        # Step 1: Specificity Hack - We append quality modifiers to the Gemini query
        refined_query = f"{query} high resolution 4k cinematic {topic_obj['keywords']}"
        
        headers = {"Authorization": os.getenv("PEXELS_KEY")}
        url = f"https://api.pexels.com/v1/search?query={refined_query}&per_page=1"
        r = requests.get(url, headers=headers).json()
        img_url = r['photos'][0]['src']['original']
        
        img_data = requests.get(img_url).content
        with open("raw.png", "wb") as f: f.write(img_data)
        
        with Image.open("raw.png") as img:
            # Color Grading: Boost Contrast and Saturation for "Viral Pop"
            img = ImageEnhance.Contrast(img).enhance(1.2)
            img = ImageEnhance.Color(img).enhance(1.3)
            
            # Smart-Crop to 9:16
            target_ratio = 9/16
            w, h = img.size
            if w/h > target_ratio:
                new_w = int(h * target_ratio)
                img = img.crop(((w - new_w)//2, 0, (w + new_w)//2, h))
            else:
                new_h = int(w / target_ratio)
                img = img.crop((0, (h - new_h)//2, w, (h + new_h)//2))
            
            img.resize((1080, 1920), Image.Resampling.LANCZOS).save("scene.png", quality=95)
        return "scene.png"
    except: return None

# --- 3. CINEMATIC MOTION (Pattern Interrupts) ---
def apply_visual_shake_zoom(clip, direction="in"):
    duration = clip.duration
    def frame_processor(get_frame, t):
        img = get_frame(t)
        h, w = img.shape[:2]
        # Aggressive zoom (0% to 20%) to keep eyes locked
        scale = 1.0 + (0.20 * (t / duration)) if direction == "in" else 1.20 - (0.20 * (t / duration))
        
        # Subtle "Handheld" shake effect
        shake_x = int(5 * np.sin(t * 10))
        shake_y = int(5 * np.cos(t * 10))
        
        resized = cv2.resize(img, (int(w*scale), int(h*scale)), interpolation=cv2.INTER_LANCZOS4)
        sy, sx = (resized.shape[0]-h)//2 + shake_y, (resized.shape[1]-w)//2 + shake_x
        
        # Boundary check for shake
        sy, sx = max(0, sy), max(0, sx)
        return resized[sy:sy+h, sx:sx+w]
    return clip.fl(frame_processor)

# --- 4. CAPTION ENGINE (3-Word Rapid Fire) ---
def create_rapid_captions(text, duration):
    txt_img = Image.new('RGBA', (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(txt_img)
    try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 95)
    except: font = ImageFont.load_default()
    
    # Text wrapping: Max 3 words per screen
    words = text.split()
    chunks = [" ".join(words[i:i+3]) for i in range(0, len(words), 3)]
    full_text = "\n".join(chunks).upper()
    
    draw.multiline_text((544, 1304), full_text, font=font, fill="black", anchor="mm", align="center", stroke_width=4)
    draw.multiline_text((540, 1300), full_text, font=font, fill="yellow", anchor="mm", align="center")
    return ImageClip(np.array(txt_img)).set_duration(duration)

# --- 5. AUTOMATED PRODUCTION ---
async def start_viral_factory():
    client = genai.Client(api_key=os.getenv("GEMINI_KEY"))
    topic_obj = random.choice(TOPIC_POOL)
    
    # The Viral Script Prompt (Hook + Mystery Arc + Loop)
    prompt = f"""
    Create a 35s viral Short script about {topic_obj['topic']}.
    1. HOOK: Start with a NEGATIVE/STAKES statement (e.g., 'Modern machines would CRUSH under this').
    2. MYSTERY ARC: Present 3 shocking examples.
    3. INFINITE LOOP: End with an open-ended fragment (e.g., 'And that is the exact reason why...').
    JSON Format: {{"title": "", "desc": "", "scenes": [{{"text": "", "search": "specific historical object", "zoom": "in/out"}}]}}
    """
    
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())

    final_clips = []
    for i, scene in enumerate(data['scenes']):
        a_path = f"v_{i}.mp3"
        # High energy: +15% rate
        await edge_tts.Communicate(scene['text'], "en-US-ChristopherNeural", rate="+15%").save(a_path)
        audio = AudioFileClip(a_path)
        
        img_path = get_viral_image(topic_obj, scene['search'])
        if img_path:
            clip = ImageClip(img_path).set_duration(audio.duration)
            clip = apply_visual_shake_zoom(clip, scene['zoom'])
            caption = create_rapid_captions(scene['text'], audio.duration)
            final_clips.append(CompositeVideoClip([clip, caption]).set_audio(audio))

    # Video Assembly
    video = concatenate_videoclips(final_clips, method="compose")
    
    # Audio Ducking Mix
    if os.path.exists("background.mp3"):
        music = AudioFileClip("background.mp3").volumex(0.12).set_duration(video.duration)
        video = video.set_audio(CompositeAudioClip([video.audio, music]))

    video.write_videofile("viral_output.mp4", fps=30, bitrate="9000k")
    
    # Uploading with SEO Title
    upload_to_youtube("viral_output.mp4", data['title'].upper() + " 🚀 #Shorts", data['desc'])

if __name__ == "__main__":
    asyncio.run(start_viral_factory())
