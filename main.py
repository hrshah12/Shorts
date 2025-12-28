import os, requests, random, json, math, numpy, io
import PIL.Image
# Correct MoviePy 2.0+ Modular Imports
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

# Fix for Pillow/MoviePy resizing logic
if not hasattr(PIL.Image, 'LANCZOS'):
    PIL.Image.LANCZOS = PIL.Image.Resampling.LANCZOS

# --- 1. SCRIPT ENGINE (MrBeast Attention Logic) ---
def generate_studio_script():
    niches = [
        "the secret engineering of deep-sea cables",
        "the terrifying reality of the vacuum catastrophe",
        "the $100 trillion resource hidden in space",
        "why scientists are afraid of the deep ocean"
    ]
    topic = random.choice(niches)
    
    prompt = f"""
    Act as a Cinema Director. Create a 55-second viral documentary script about {topic}.
    1. HOOK: First 3 seconds must be a shocking, high-stakes claim.
    2. LOOP: The final word must lead back to the first word.
    3. TITLE: Viral clickbait title in ALL CAPS.
    4. SCENES: Provide 15 scenes. Each scene needs 'visual_query' and 'text'.
    Return JSON only: {{"title": "", "description": "", "scenes": [{{"text": "", "visual_query": ""}}]}}
    """
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    # Clean the response string for JSON parsing
    raw_json = resp.text.replace("```json", "").replace("```", "").strip()
    data = json.loads(raw_json)
    data['title'] = f"{data['title'].upper()} #Shorts #4K"
    return data

# --- 2. MOTION EFFECT (KEN BURNS) ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        # Smooth 12% zoom-in for cinematic energy
        zoom = 1 + (0.12 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Center crop back to 1080x1920
        x, y = (new_size[0] - 1080) / 2, (new_size[1] - 1920) / 2
        img = img.crop([x, y, x + 1080, y + 1920])
        return numpy.array(img)
    return clip.transform(effect)

# --- 3. GEMINI IMAGE GENERATION (9:16) ---
def generate_visual_with_gemini(prompt_text, index):
    print(f"🎬 Creating AI Visual {index}: {prompt_text[:30]}...")
    try:
        # Using Gemini 2.5 Flash Image for precise 9:16 visuals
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
                path = f"ai_scene_{index}.png"
                PIL.Image.open(io.BytesIO(part.inline_data.data)).save(path)
                return path
    except Exception as e:
        print(f"⚠️ Image Gen Error: {e}")
    return None

# --- 4. THE PRODUCTION PIPELINE ---
def create_studio_short():
    data = generate_studio_script()
    print(f"🚀 Title Generated: {data['title']}")
    
    # Generate Narrator Voice via ElevenLabs
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    
    # Audio Ducking Setup (Music at 8% volume)
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").with_volume_scaled(0.08).with_duration(voice.duration)
        final_audio = CompositeAudioClip([voice, bg])
    else:
        final_audio = voice

    # Timing per scene (including 0.4s overlap for transitions)
    clip_dur = (voice.duration / len(data['scenes'])) + 0.4
    final_clips = []

    for i, scene in enumerate(data['scenes']):
        img_path = generate_visual_with_gemini(scene['visual_query'], i)
        if img_path:
            # Load and resize image to portrait height
            clip = ImageClip(img_path).with_duration(clip_dur).resized(height=1920)
        else:
            # Fallback to black screen if AI generation fails
            clip = ColorClip(size=(1080, 1920), color=(0,0,0)).with_duration(clip_dur)

        # Apply Modern Transition Effects and Motion
        clip = clip.with_effects([vfx.FadeIn(0.4)])
        clip = apply_ken_burns(clip, clip_dur)
        final_clips.append(clip)

    # Seamless Concatenation (Padding handles the overlap cross-fade)
    final_v = concatenate_videoclips(final_clips, method="compose", padding=-0.4)
    final_v = final_v.with_audio(final_audio).with_duration(voice.duration)
    
    # Final Write at 24fps (Cinematic Frame Rate)
    final_v.write_videofile("studio_final.mp4", fps=24, codec="libx264", audio_codec="aac")
    print(f"✅ FINAL RENDER COMPLETE: {data['title']}")

if __name__ == "__main__":
    create_studio_short()
