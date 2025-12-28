import os, requests, random, json, math, numpy, io, time
import PIL.Image
# Modern MoviePy 2.0+ Modular Imports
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

# Fix for Pillow/MoviePy compatibility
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

# --- 2. THE ULTIMATE PRODUCTION PIPELINE ---
def create_studio_short():
    # A. Generate Script (MrBeast Attention Style)
    prompt = "Create a 50-second viral script about 'The Hidden Dangers of Artificial Intelligence'. Return JSON: {'title': '', 'description': '', 'scenes': [{'text': '', 'visual_query': ''}]}"
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # B. Generate Voiceover
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    voice = AudioFileClip("voice.mp3")

    clip_dur = (voice.duration / len(data['scenes'])) + 0.4
    final_clips = []

    # C. SMART SCENE PROCESSING
    for i, scene in enumerate(data['scenes']):
        print(f"🎬 Processing Scene {i}...")
        clip = None
        
        # --- PHASE 1: Try Gemini AI Image ---
        try:
            response = client_gemini.models.generate_content(
                model="gemini-3-pro-image-preview", 
                contents=[f"Cinematic 4K, 9:16 aspect ratio: {scene['visual_query']}"],
                config=types.GenerateContentConfig(response_modalities=["IMAGE"])
            )
            for part in response.parts:
                if part.inline_data:
                    path = f"ai_{i}.png"
                    PIL.Image.open(io.BytesIO(part.inline_data.data)).save(path)
                    clip = ImageClip(path).with_duration(clip_dur).resized(height=1920)
                    break
        except Exception as e:
            print(f"⚠️ AI Quota Hit/Error. Trying Pexels Fallback...")
        
        # --- PHASE 2: Fallback to Pexels Video ---
        if clip is None:
            try:
                url = f"https://api.pexels.com/videos/search?query={scene['visual_query']}&per_page=1&orientation=portrait"
                r = requests.get(url, headers={"Authorization": PEXELS_KEY}).json()
                v_url = r['videos'][0]['video_files'][0]['link']
                with open(f"v_{i}.mp4", 'wb') as f: f.write(requests.get(v_url).content)
                clip = VideoFileClip(f"v_{i}.mp4").resized(height=1920).with_duration(clip_dur)
            except:
                # --- PHASE 3: Absolute Last Resort (Black Frame) ---
                print("⚠️ Pexels failed. Using safe black frame.")
                clip = ColorClip(size=(1080, 1920), color=(0,0,0), duration=clip_dur)

        # D. APPLY EFFECTS WITH ATTRIBUTE SAFETY
        # This check prevents the 'AttributeError' if ColorClip is used
        if hasattr(clip, 'with_effects'):
            clip = clip.with_effects([vfx.FadeIn(0.4)])
            # Only apply motion if it's an Image (Videos already move)
            if isinstance(clip, ImageClip):
                clip = apply_ken_burns(clip, clip_dur)
        
        final_clips.append(clip)
        time.sleep(12) # Stay within 5-per-minute Free Tier limits

    # E. FINAL ASSEMBLY
    final_v = concatenate_videoclips(final_clips, method="compose", padding=-0.4)
    final_v = final_v.with_audio(voice).with_duration(voice.duration)
    final_v.write_videofile("final_render.mp4", fps=24, codec="libx264")
    print(f"✅ RENDER COMPLETE: {data['title']}")

if __name__ == "__main__":
    create_studio_short()
