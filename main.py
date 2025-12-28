import os, requests, json, math, numpy, io, time, base64
import PIL.Image
from moviepy.video.VideoClip import ImageClip, ColorClip
from moviepy.video.io.VideoFileClip import VideoFileClip
from moviepy.audio.io.AudioFileClip import AudioFileClip
from moviepy.video.compositing.concatenate import concatenate_videoclips
from moviepy.audio.AudioClip import CompositeAudioClip
from google import genai
from elevenlabs.client import ElevenLabs

# --- CLIENTS & KEYS ---
STABILITY_KEY = os.getenv('STABILITY_KEY')
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")

client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- STABILITY AI REST LOGIC (9:16 Vertical) ---
def generate_stability_image(prompt, index):
    url = "https://api.stability.ai/v2beta/stable-image/generate/core"
    headers = {
        "authorization": f"Bearer {STABILITY_KEY}",
        "accept": "image/*"
    }
    # Using 'core' model which is the 2025 flagship for cost/quality balance
    data = {
        "prompt": f"Cinematic, 4K, vertical 9:16 aspect ratio: {prompt}",
        "output_format": "webp",
        "aspect_ratio": "9:16"
    }
    
    response = requests.post(url, headers=headers, files={"none": ''}, data=data)
    
    if response.status_code == 200:
        path = f"ai_{index}.webp"
        with open(path, 'wb') as f:
            f.write(response.content)
        return path
    else:
        print(f"   ❌ Stability Error: {response.json()}")
        return None

# --- KEN BURNS MOTION ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.15 * (t / duration)) # 15% slow zoom
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x, y = (new_size[0] - 1080) / 2, (new_size[1] - 1920) / 2
        return numpy.array(img.crop([x, y, x + 1080, y + 1920]))
    return clip.transform(effect)

def create_studio_short():
    # 1. SCRIPT (Gemini 2.5 Flash)
    prompt = "Create a 55s viral script about 'Forbidden Archaeology'. Return JSON: {'scenes': [{'text': '', 'precise_query': '', 'simple_query': ''}]}"
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # 2. AUDIO (ElevenLabs -> Fallback)
    full_text = " ".join([s['text'] for s in data['scenes']])
    try:
        audio_gen = client_eleven.text_to_speech.convert(text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5")
        with open("voice.mp3", "wb") as f:
            for chunk in audio_gen: f.write(chunk)
    except:
        from gtts import gTTS
        gTTS(text=full_text, lang='en').save("voice.mp3")

    voice = AudioFileClip("voice.mp3")
    clip_dur = (voice.duration / len(data['scenes']))
    final_clips = []

    # 3. PRODUCTION LOOP
    for i, scene in enumerate(data['scenes']):
        print(f"🎬 Scene {i}...")
        image_path = generate_stability_image(scene['precise_query'], i)
        
        if image_path:
            clip = ImageClip(image_path).with_duration(clip_dur).resized(height=1920)
            clip = apply_ken_burns(clip, clip_dur)
        else:
            # PEXELS FALLBACK
            try:
                headers = {"Authorization": PEXELS_KEY}
                q = scene['simple_query'].split()[0]
                url = f"https://api.pexels.com/videos/search?query={q}&per_page=1&orientation=portrait"
                v_data = requests.get(url, headers=headers).json()
                v_url = v_data['videos'][0]['video_files'][0]['link']
                with open(f"v_{i}.mp4", 'wb') as f: f.write(requests.get(v_url).content)
                clip = VideoFileClip(f"v_{i}.mp4").resized(height=1920).with_duration(clip_dur)
            except:
                clip = ColorClip(size=(1080, 1920), color=(20, 20, 30)).with_duration(clip_dur)

        final_clips.append(clip)

    # 4. FINAL ASSEMBLY & CINEMATIC AUDIO DUCKING
    final_v = concatenate_videoclips(final_clips, method="compose")
    
    # Check for background.mp3
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").with_volume_scaled(0.12).with_duration(voice.duration)
        final_v.audio = CompositeAudioClip([voice, bg])
    else:
        final_v.audio = voice
    
    final_v.write_videofile("studio_final.mp4", fps=24, codec="libx264", audio_codec="aac")
    print("🚀 Video Complete!")

if __name__ == "__main__":
    create_studio_short()
