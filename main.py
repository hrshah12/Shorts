import os, requests, random, json, math, numpy
import PIL.Image, io
from moviepy.editor import VideoFileClip, AudioFileClip, CompositeVideoClip, concatenate_videoclips, ImageClip, CompositeAudioClip
import moviepy.video.fx.all as vfx
from google import genai
from google.genai import types

# --- CONFIG & CLIENTS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
client = genai.Client(api_key=GEMINI_KEY)

if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

# --- 1. THE MRBEAST SCRIPT ENGINE ---
def generate_studio_script():
    niches = [
        "the terrifying reality of the vacuum catastrophe",
        "why scientists are afraid of the deep ocean",
        "the $100 trillion resource hidden in space",
        "the biological hack that stops aging",
        "the most expensive engineering mistake in history"
    ]
    topic = random.choice(niches)
    
    prompt = f"""
    Act as a Lead Director for a high-end documentary. Create a 55-second script about {topic}.
    1. THE HOOK: The first 2 seconds must be a 'High-Stakes' mystery.
    2. THE LOOP: The final word must lead perfectly into the first word.
    3. THE TITLE: Create an extreme clickbait title in ALL CAPS with emojis.
    4. VISUALS: 15 scenes. For each, provide a 'visual_query' (hyper-specific) and 'text' (narration).
    Return JSON only. Format: {{"title": "", "description": "", "scenes": [{{"text": "", "visual_query": ""}}]}}
    """
    resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    data['title'] = data['title'].upper() + " #Shorts #4K"
    return data

# --- 2. CINEMATIC VISUAL GENERATION ---
def generate_visual_with_gemini(prompt_text, index):
    print(f"🎨 Gemini Image Gen {index}: {prompt_text}")
    try:
        # Using the Flash model for image generation
        response = client.models.generate_content(
            model="gemini-2.0-flash", # Note: Gemini 2.0 Flash handles multimodal output
            contents=[f"Cinematic 4K documentary photography, 9:16 aspect ratio, ultra-detailed: {prompt_text}"],
            config=types.GenerateContentConfig(response_modalities=["IMAGE"])
        )
        for part in response.parts:
            if part.inline_data:
                img = PIL.Image.open(io.BytesIO(part.inline_data.data))
                path = f"ai_v_{index}.png"
                img.save(path)
                return path
    except Exception as e:
        print(f"Image Gen Error: {e}")
    return None

def fetch_pexels_video(query, index):
    url = f"https://api.pexels.com/videos/search?query={query}&per_page=1&orientation=portrait"
    r = requests.get(url, headers={"Authorization": PEXELS_KEY}).json()
    if r.get('videos'):
        vid_url = r['videos'][0]['video_files'][0]['link']
        path = f"v_{index}.mp4"
        with open(path, 'wb') as f: f.write(requests.get(vid_url).content)
        return path
    return None

# --- 3. CINEMATIC EFFECTS ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.1 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Center crop back to 1080x1920
        x = (new_size[0] - 1080) / 2
        y = (new_size[1] - 1920) / 2
        img = img.crop([x, y, x + 1080, y + 1920])
        return numpy.array(img)
    return clip.fl(effect)

# --- 4. THE STUDIO PIPELINE ---
def create_ultimate_studio_short():
    data = generate_studio_script()
    with open("metadata.json", "w") as f: json.dump({"title": data['title'], "description": data['description']}, f)

    # Audio with Ducking
    full_text = " ".join([s['text'] for s in data['scenes']])
    # Generate Voice
    eleven_client = ElevenLabs(api_key=os.getenv("ELEVEN_KEY"))
    audio_gen = eleven_client.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    # Ducking Background Music (Ensure you have a background.mp3 file!)
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.08).set_duration(voice.duration)
        final_audio = CompositeAudioClip([voice, bg])
    else:
        final_audio = voice

    clip_dur = (voice.duration / len(data['scenes'])) + 0.4
    final_clips = []

    for i, scene in enumerate(data['scenes']):
        vid_path = fetch_pexels_video(scene['visual_query'], i)
        if vid_path:
            clip = VideoFileClip(vid_path).resize(height=1920).crop(x_center=540, width=1080)
        else:
            img_path = generate_visual_with_gemini(scene['visual_query'], i)
            clip = ImageClip(img_path).set_duration(clip_dur).resize(height=1920)
        
        clip = clip.set_duration(clip_dur).crossfadein(0.4)
        clip = apply_ken_burns(clip, clip_dur)
        final_clips.append(clip)

    # Merge with 'compose' method to remove jitter
    final_v = concatenate_videoclips(final_clips, method="compose", padding=-0.4)
    final_v = final_v.set_audio(final_audio).set_duration(voice.duration)
    final_v.write_videofile("final_short.mp4", fps=24, codec="libx264")

if __name__ == "__main__":
    create_ultimate_studio_short()

