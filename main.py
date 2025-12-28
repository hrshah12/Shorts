import os, requests, random, json, math, numpy, io, time
import PIL.Image
from moviepy.video.VideoClip import ColorClip, ImageClip
from moviepy.video.io.VideoFileClip import VideoFileClip
from moviepy.audio.io.AudioFileClip import AudioFileClip
from moviepy.video.compositing.CompositeVideoClip import CompositeVideoClip
from moviepy.video.compositing.concatenate import concatenate_videoclips
import moviepy.video.fx as vfx

from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs

# --- CLIENTS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

if not hasattr(PIL.Image, 'LANCZOS'):
    PIL.Image.LANCZOS = PIL.Image.Resampling.LANCZOS

def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.15 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x, y = (new_size[0] - 1080) / 2, (new_size[1] - 1920) / 2
        return numpy.array(img.crop([x, y, x + 1080, y + 1920]))
    return clip.transform(effect)

def create_studio_short():
    # 1. Generate Script
    prompt = "Create a 50-second script about 'Space Discoveries'. Return JSON: {'scenes': [{'text': '...', 'visual_query': 'nebula'}]}"
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # 2. Generate Voice
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5")
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    voice = AudioFileClip("voice.mp3")

    clip_dur = (voice.duration / len(data['scenes'])) + 0.1
    final_clips = []

    for i, scene in enumerate(data['scenes']):
        print(f"🎬 Scene {i}...")
        clip = None
        
        # TRY AI IMAGE
        try:
            res = client_gemini.models.generate_content(
                model="gemini-3-pro-image-preview", 
                contents=[f"4K cinematic, 9:16: {scene['visual_query']}"],
                config=types.GenerateContentConfig(response_modalities=["IMAGE"])
            )
            for part in res.parts:
                if part.inline_data:
                    path = f"ai_{i}.png"
                    PIL.Image.open(io.BytesIO(part.inline_data.data)).save(path)
                    clip = ImageClip(path).with_duration(clip_dur).resized(height=1920)
                    clip = apply_ken_burns(clip, clip_dur)
                    break
        except:
            # TRY PEXELS VIDEO
            try:
                query = scene['visual_query'].split(",")[0] # Simplified query
                url = f"https://api.pexels.com/videos/search?query={query}&per_page=1&orientation=portrait"
                r = requests.get(url, headers={"Authorization": PEXELS_KEY}).json()
                v_url = r['videos'][0]['video_files'][0]['link']
                with open(f"v_{i}.mp4", 'wb') as f: f.write(requests.get(v_url).content)
                clip = VideoFileClip(f"v_{i}.mp4").resized(height=1920).with_duration(clip_dur)
            except:
                # SAFE BLACK FRAME (No methods called on it to avoid errors)
                clip = ColorClip(size=(1080, 1920), color=(0,0,0)).with_duration(clip_dur)

        final_clips.append(clip)
        time.sleep(12) # Essential 429 Quota protection

    # 3. Final Assembly (The "Ironclad" Way)
    final_v = concatenate_videoclips(final_clips, method="compose")
    
    # FIX: Direct property assignment for audio and duration
    final_v.audio = voice
    final_v = final_v.with_duration(voice.duration)
    
    final_v.write_videofile("studio_final.mp4", fps=24, codec="libx264", audio_codec="aac")
    print("✅ Success!")

if __name__ == "__main__":
    create_studio_short()
