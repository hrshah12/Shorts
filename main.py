import os, requests, random, json, math, numpy, io, time
import PIL.Image
from moviepy.video.VideoClip import ImageClip
from moviepy.video.io.VideoFileClip import VideoFileClip
from moviepy.audio.io.AudioFileClip import AudioFileClip
from moviepy.video.compositing.concatenate import concatenate_videoclips
from moviepy.audio.AudioClip import CompositeAudioClip
from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs

# --- CONFIG & CLIENTS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# IMAGE MODEL PRIORITY
IMAGE_MODELS = ["gemini-3-pro-image-preview", "gemini-2.5-flash-image", "gemini-2.0-flash"]

# --- CINEMATIC MOTION ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.18 * (t / duration)) # Slightly more aggressive 18% zoom for energy
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x, y = (new_size[0] - 1080) / 2, (new_size[1] - 1920) / 2
        return numpy.array(img.crop([x, y, x + 1080, y + 1920]))
    return clip.transform(effect)

# --- THE PRODUCTION PIPELINE ---
def create_studio_short():
    # 1. GENERATE MRBEAST-STYLE RETENTION SCRIPT
    prompt = """
    Act as a MrBeast Viral Director. Create a 55-second high-stakes script about 'Hidden Military Bases'.
    - HOOK: First 2 seconds must be a 'Wait, what?!' moment.
    - VISUALS: 15 scenes. Provide a 'precise_query' (hyper-detailed) and 'simple_query' (1-2 words).
    Return JSON: {"title": "", "scenes": [{"text": "", "precise_query": "", "simple_query": ""}]}
    """
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # 2. VOICE & MUSIC (WITH DUCKING)
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5")
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    
    # Background Music with Ducking (8% volume)
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").with_volume_scaled(0.08).with_duration(voice.duration)
        final_audio = CompositeAudioClip([voice, bg])
    else:
        final_audio = voice

    clip_dur = (voice.duration / len(data['scenes']))
    final_clips = []

    # 3. THE SMART SEARCH LOOP
    for i, scene in enumerate(data['scenes']):
        print(f"🎬 Scene {i}: Attempting Pin-Point Precision...")
        clip = None
        
        # --- PHASE A: HIGH-PRECISION AI MODELS ---
        for model_name in IMAGE_MODELS:
            try:
                res = client_gemini.models.generate_content(
                    model=model_name, 
                    contents=[f"Cinematic 4K, Masterpiece documentary photography, 9:16: {scene['precise_query']}"],
                    config=types.GenerateContentConfig(response_modalities=["IMAGE"])
                )
                for part in res.parts:
                    if part.inline_data:
                        path = f"ai_{i}.png"
                        PIL.Image.open(io.BytesIO(part.inline_data.data)).save(path)
                        clip = ImageClip(path).with_duration(clip_dur).resized(height=1920)
                        clip = apply_ken_burns(clip, clip_dur)
                        print(f"   ✅ AI Precision Success ({model_name})")
                        break
                if clip: break
            except: continue

        # --- PHASE B: PEXELS FALLBACK (REDUCED DESCRIPTION) ---
        if clip is None:
            print(f"   ⚠️ AI Failed. Switching to Simple Search: {scene['simple_query']}")
            try:
                url = f"https://api.pexels.com/videos/search?query={scene['simple_query']}&per_page=1&orientation=portrait"
                r = requests.get(url, headers={"Authorization": PEXELS_KEY}).json()
                v_url = r['videos'][0]['video_files'][0]['link']
                with open(f"v_{i}.mp4", 'wb') as f: f.write(requests.get(v_url).content)
                clip = VideoFileClip(f"v_{i}.mp4").resized(height=1920).with_duration(clip_dur)
            except:
                print("   ❌ Simple Search failed. Extending Previous.")

        # --- PHASE C: CONTINUITY FALLBACK ---
        if clip:
            final_clips.append(clip)
        elif final_clips:
            last = final_clips[-1]
            final_clips[-1] = last.with_duration(last.duration + clip_dur)

        time.sleep(12) # MANDATORY: Protect your Quota from 429 errors

    # 4. FINAL ASSEMBLY
    final_v = concatenate_videoclips(final_clips, method="compose")
    final_v.audio = final_audio
    final_v = final_v.with_duration(voice.duration)
    
    final_v.write_videofile("studio_final.mp4", fps=24, codec="libx264", audio_codec="aac")
    print(f"🚀 PRODUCTION COMPLETE: {data.get('title', 'Viral Short')}")

if __name__ == "__main__":
    create_studio_short()
