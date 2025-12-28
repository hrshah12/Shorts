import os, requests, random, json, math, numpy, io
import PIL.Image
# Unified Imports for MoviePy (Fixes potential 'editor' import issues)
from moviepy.video.VideoClip import ColorClip, ImageClip
from moviepy.video.io.VideoFileClip import VideoFileClip
from moviepy.audio.io.AudioFileClip import AudioFileClip
from moviepy.video.compositing.CompositeVideoClip import CompositeVideoClip
from moviepy.video.compositing.concatenate import concatenate_videoclips
from moviepy.audio.AudioClip import CompositeAudioClip
import moviepy.video.fx.all as vfx

from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs # FIX: Required for 2025 SDK

# --- 1. CONFIGURATION ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# Fix for Pillow/MoviePy compatibility
if not hasattr(PIL.Image, 'LANCZOS'):
    PIL.Image.LANCZOS = PIL.Image.Resampling.LANCZOS

# --- 2. THE SCRIPT ENGINE (MrBeast Attention Logic) ---
def generate_studio_script():
    niches = [
        "the secret engineering of deep-sea cables",
        "the terrifying reality of the vacuum catastrophe",
        "the $100 trillion resource hidden in space",
        "why scientists are afraid of the deep ocean"
    ]
    topic = random.choice(niches)
    
    prompt = f"""
    Act as a Lead Director. Create a 55-second script about {topic}.
    1. HOOK: First 2 seconds must be a high-stakes question.
    2. LOOP: The last word must perfectly trigger the first word of the script.
    3. TITLE: Create an extreme clickbait title in ALL CAPS.
    4. SCENES: Provide 15 scenes. Each scene needs 'visual_query' and 'text'.
    Return JSON only: {{"title": "", "description": "", "scenes": [{{"text": "", "visual_query": ""}}]}}
    """
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    data['title'] = data['title'].upper() + " #Shorts #4K"
    return data

# --- 3. DYNAMIC MOTION (Ken Burns) ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        # Subtle zoom-in (10%)
        zoom = 1 + (0.1 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Center crop to 1080x1920
        x = (new_size[0] - 1080) / 2
        y = (new_size[1] - 1920) / 2
        img = img.crop([x, y, x + 1080, y + 1920])
        return numpy.array(img)
    return clip.fl(effect)

# --- 4. GEMINI IMAGE GENERATION (Pin-Precise) ---
def generate_visual_with_gemini(prompt_text, index):
    print(f"🎨 Generating AI Scene {index}...")
    try:
        response = client_gemini.models.generate_content(
            model="gemini-2.5-flash-image",
            contents=[f"Cinematic 4K documentary photography, 9:16 aspect ratio, ultra-detailed: {prompt_text}"],
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio="9:16")
            )
        )
        for part in response.parts:
            if part.inline_data:
                img = PIL.Image.open(io.BytesIO(part.inline_data.data))
                path = f"ai_scene_{index}.png"
                img.save(path)
                return path
    except Exception as e:
        print(f"⚠️ AI Image Gen failed: {e}")
    return None

# --- 5. THE ULTIMATE WORKFLOW ---
def create_studio_short():
    data = generate_studio_script()
    
    # Generate Narrator Voice
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    
    # Audio Ducking (Music at 8% volume)
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.08).set_duration(voice.duration)
        final_audio = CompositeAudioClip([voice, bg])
    else:
        final_audio = voice

    # Time per scene with overlap for smooth transitions
    clip_dur = (voice.duration / len(data['scenes'])) + 0.4
    final_clips = []

    for i, scene in enumerate(data['scenes']):
        img_path = generate_visual_with_gemini(scene['visual_query'], i)
        if img_path:
            clip = ImageClip(img_path).set_duration(clip_dur).resize(height=1920)
        else:
            # Emergency Black Screen
            clip = ColorClip(size=(1080, 1920), color=(0,0,0)).set_duration(clip_dur)

        # Apply Smoothness & Motion
        clip = clip.crossfadein(0.4) # Remove jitter with fade
        clip = apply_ken_burns(clip, clip_dur)
        final_clips.append(clip)

    # Concatenate with overlap padding to ensure no "jumps"
    final_v = concatenate_videoclips(final_clips, method="compose", padding=-0.4)
    final_v = final_v.set_audio(final_audio).set_duration(voice.duration)
    
    final_v.write_videofile("studio_final.mp4", fps=24, codec="libx264")
    print(f"✅ PRODUCTION COMPLETE: {data['title']}")

if __name__ == "__main__":
    create_studio_short()

