import PIL.Image
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS
import os, requests, json, math, numpy, io, time
from urllib.parse import quote
import PIL.Image
from moviepy.editor import ImageClip, ColorClip, VideoFileClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip
from google import genai
from elevenlabs.client import ElevenLabs

# --- KEYS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- NEW: Pollinations Visual Fetcher (NO KEY NEEDED) ---
def get_pollinations_image(prompt, index):
    print(f"🎨 Generating AI Image for Scene {index}...")
    # Encode prompt for URL
    encoded_prompt = quote(f"Cinematic 4K, vertical 9:16 aspect ratio, photorealistic, {prompt}")
    url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1080&height=1920&model=flux&nologo=true"
    
    try:
        response = requests.get(url, timeout=30)
        if response.status_code == 200:
            path = f"ai_{index}.jpg"
            with open(path, 'wb') as f:
                f.write(response.content)
            return path
    except Exception as e:
        print(f"⚠️ Pollinations failed: {e}")
    return None

# --- KEN BURNS (v1.0.3) ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.12 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x, y = (new_size[0] - 1080) / 2, (new_size[1] - 1920) / 2
        return numpy.array(img.crop([x, y, x + 1080, y + 1920]))
    return clip.fl(effect)

def create_studio_short():
    # 1. SCRIPT GENERATION
    prompt = "Create a 55s viral MrBeast-style script about 'Unknown Ocean Creatures'. Return ONLY JSON: {'title': '', 'description': '', 'tags': [], 'scenes': [{'text': '', 'visual_query': ''}]}"
    resp = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # 2. METADATA FIX (Crucial for Uploader)
    meta_path = "metadata.json"
    with open(meta_path, "w") as f:
        json.dump({
            "title": data.get("title", "Mystery of the Deep"),
            "description": data.get("description", "AI exploration of the ocean's secrets."),
            "tags": data.get("tags", ["Shorts", "Nature", "AI"])
        }, f)
    print(f"✅ {meta_path} saved successfully!")

    # 3. AUDIO (ElevenLabs -> Fallback)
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

    # 4. VISUAL PRODUCTION
    for i, scene in enumerate(data['scenes']):
        img_path = get_pollinations_image(scene['visual_query'], i)
        
        if img_path:
            clip = ImageClip(img_path).set_duration(clip_dur).resize(height=1920)
            clip = apply_ken_burns(clip, clip_dur)
        else:
            # Emergency background if AI fails
            clip = ColorClip(size=(1080, 1920), col=(20, 20, 40)).set_duration(clip_dur)
        
        final_clips.append(clip)

    # 5. ASSEMBLY & AUDIO DUCKING
    final_v = concatenate_videoclips(final_clips, method="compose")
    
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.12).set_duration(voice.duration)
        final_v = final_v.set_audio(CompositeAudioClip([voice, bg]))
    else:
        final_v = final_v.set_audio(voice)
    
    final_v.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    print("🚀 Video Rendered: final_short.mp4")

if __name__ == "__main__":
    create_studio_short()

