import os, requests, json, math, numpy, io, time
import PIL.Image
from moviepy.editor import ImageClip, ColorClip, VideoFileClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip
from google import genai
from elevenlabs.client import ElevenLabs

# --- CLIENTS & KEYS ---
STABILITY_KEY = os.getenv('STABILITY_KEY')
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")

client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- STABILITY AI REST LOGIC ---
def generate_stability_image(prompt, index):
    url = "https://api.stability.ai/v2beta/stable-image/generate/core"
    headers = {
        "authorization": f"Bearer {STABILITY_KEY}",
        "accept": "image/*"
    }
    data = {
        "prompt": f"Cinematic, 4K, vertical 9:16: {prompt}",
        "output_format": "webp",
        "aspect_ratio": "9:16"
    }
    response = requests.post(url, headers=headers, files={"none": ''}, data=data)
    if response.status_code == 200:
        path = f"ai_{index}.webp"
        with open(path, 'wb') as f: f.write(response.content)
        return path
    return None

# --- KEN BURNS (Restored v1.0.3 compatible) ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.15 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x, y = (new_size[0] - 1080) / 2, (new_size[1] - 1920) / 2
        return numpy.array(img.crop([x, y, x + 1080, y + 1920]))
    return clip.fl(effect) # Uses .fl instead of .transform for v1.0.3

def create_studio_short():
    # 1. SCRIPT
    prompt = "Create a 55s viral script about 'Space Mysteries'. JSON: {'scenes': [{'text': '', 'precise_query': '', 'simple_query': ''}]}"
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # 2. AUDIO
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

    # 3. PRODUCTION
    for i, scene in enumerate(data['scenes']):
        print(f"🎬 Scene {i}...")
        image_path = generate_stability_image(scene['precise_query'], i)
        
        if image_path:
            clip = ImageClip(image_path).set_duration(clip_dur).resize(height=1920)
            clip = apply_ken_burns(clip, clip_dur)
        else:
            try:
                headers = {"Authorization": PEXELS_KEY}
                q = scene['simple_query'].split()[0]
                url = f"https://api.pexels.com/videos/search?query={q}&per_page=1&orientation=portrait"
                v_url = requests.get(url, headers=headers).json()['videos'][0]['video_files'][0]['link']
                with open(f"v_{i}.mp4", 'wb') as f: f.write(requests.get(v_url).content)
                clip = VideoFileClip(f"v_{i}.mp4").resize(height=1920).set_duration(clip_dur)
            except:
                clip = ColorClip(size=(1080, 1920), col=(20, 20, 30)).set_duration(clip_dur)

        final_clips.append(clip)

    # 4. ASSEMBLY & DUCKING
    final_v = concatenate_videoclips(final_clips, method="compose")
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.12).set_duration(voice.duration)
        final_v = final_v.set_audio(CompositeAudioClip([voice, bg]))
    else:
        final_v = final_v.set_audio(voice)
    
    final_v.write_videofile("final_short.mp4", fps=24, codec="libx264")

if __name__ == "__main__":
    create_studio_short()

