import os, requests, random, json, math, numpy, io, time
import PIL.Image
# Modern MoviePy 2.0+ Imports
from moviepy.video.VideoClip import ColorClip, ImageClip
from moviepy.video.io.VideoFileClip import VideoFileClip
from moviepy.audio.io.AudioFileClip import AudioFileClip
from moviepy.video.compositing.CompositeVideoClip import CompositeVideoClip
from moviepy.video.compositing.concatenate import concatenate_videoclips
from moviepy.audio.AudioClip import CompositeAudioClip
import moviepy.video.fx as vfx

from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs

# --- CONFIG & CLIENTS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# Fix for Pillow/MoviePy resizing
if not hasattr(PIL.Image, 'LANCZOS'):
    PIL.Image.LANCZOS = PIL.Image.Resampling.LANCZOS

# --- 1. MOTION EFFECT (KEN BURNS) ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.12 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x, y = (new_size[0] - 1080) / 2, (new_size[1] - 1920) / 2
        return numpy.array(img.crop([x, y, x + 1080, y + 1920]))
    return clip.transform(effect)

# --- 2. RETRY-SAFE IMAGE GENERATION ---
def generate_visual_with_retry(prompt_text, index, max_retries=3):
    """Generates image with exponential backoff to fix 429 Quota Errors."""
    print(f"🎬 Creating AI Visual {index}...")
    for attempt in range(max_retries):
        try:
            response = client_gemini.models.generate_content(
                model="gemini-2.5-flash-image", 
                contents=[f"Cinematic 4K documentary photography, 9:16 aspect ratio: {prompt_text}"],
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio="9:16")
                )
            )
            for part in response.parts:
                if part.inline_data:
                    path = f"ai_scene_{index}.png"
                    PIL.Image.open(io.BytesIO(part.inline_data.data)).save(path)
                    return path
        except Exception as e:
            if "429" in str(e):
                wait = (2 ** attempt) + 5
                print(f"⚠️ Quota hit. Backing off for {wait}s...")
                time.sleep(wait)
            else:
                print(f"⚠️ Image Gen Error: {e}")
                break
    return None

# --- 3. THE PRODUCTION PIPELINE ---
def create_studio_short():
    # Generate Script
    niches = ["the terrifying reality of vacuum decay", "hidden engineering of the Burj Khalifa"]
    topic = random.choice(niches)
    prompt = f"Create a 55-second viral script about {topic}. Return JSON with 'title', 'description', and 15 'scenes' (text/visual_query)."
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # Generate Narrator Voice
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    
    # Audio Ducking
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").with_volume_scaled(0.08).with_duration(voice.duration)
        final_audio = CompositeAudioClip([voice, bg])
    else:
        final_audio = voice

    clip_dur = (voice.duration / len(data['scenes'])) + 0.4
    final_clips = []

    # --- THE STABILIZED LOOP ---
    for i, scene in enumerate(data['scenes']):
        img_path = generate_visual_with_retry(scene['visual_query'], i)
        
        if img_path:
            clip = ImageClip(img_path).with_duration(clip_dur).resized(height=1920)
        else:
            # FIX: Create ColorClip with duration directly (MoviePy 2.0 syntax)
            print(f"⚠️ Falling back to black frame for scene {i}")
            clip = ColorClip(size=(1080, 1920), color=(0,0,0), duration=clip_dur)

        clip = clip.with_effects([vfx.FadeIn(0.4)])
        clip = apply_ken_burns(clip, clip_dur)
        final_clips.append(clip)

        # THROTTLING: Stay under the 5-per-minute Free Tier limit
        if i < len(data['scenes']) - 1:
            print(f"⏳ Respecting Rate Limits: Waiting 12s...")
            time.sleep(12) 

    final_v = concatenate_videoclips(final_clips, method="compose", padding=-0.4)
    final_v = final_v.with_audio(final_audio).with_duration(voice.duration)
    final_v.write_videofile("studio_final.mp4", fps=24, codec="libx264")
    print("✅ Video Rendered Successfully!")

if __name__ == "__main__":
    create_studio_short()
