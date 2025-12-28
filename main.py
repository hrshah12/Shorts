import os, json, math, numpy, time
from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip, ColorClip
import PIL.Image

# --- 1. CONFIGURATION ---
# We use only the API Key. This is the "fast-track" for 2025.
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

# IMPORTANT: No 'vertexai=True' here. This fixes the 401 Unauthenticated error.
client_google = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- 2. IMAGEN 3 ENGINE (PRO QUALITY) ---
def get_pro_visual(prompt, index):
    print(f"🎨 Imagen 3: Generating Scene {index}...")
    try:
        # We use the 'imagen-3.0-generate-002' model directly through the standard API
        response = client_google.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic masterpiece, vertical 9:16, 8k resolution, realistic lighting, highly detailed: {prompt}",
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="9:16",
                safety_filter_level="BLOCK_ONLY_HIGH"
            )
        )
        if response.generated_images:
            path = f"scene_{index}.png"
            with open(path, "wb") as f:
                f.write(response.generated_images[0].image.image_bytes)
            return path
    except Exception as e:
        print(f"⚠️ Imagen 3 Error: {e}")
    return None

# --- 3. MOTION ENGINE (Viral Retention) ---
def apply_ken_burns(clip, duration):
    w, h = 1080, 1920
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        # Slow zoom from 100% to 115% to keep eyes locked on the screen
        zoom = 1 + (0.15 * (t / duration))
        new_size = (math.ceil(w * zoom), math.ceil(h * zoom))
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Re-center the crop to 9:16
        x = (new_size[0] - w) / 2
        y = (new_size[1] - h) / 2
        return numpy.array(img.crop([x, y, x + w, y + h]))
    return clip.fl(effect)

# --- 4. PRODUCTION PIPELINE ---
def make_viral_short():
    # A. AI Scripting
    print("✍️ Drafting high-retention script...")
    topic = "The hidden ocean inside Jupiter's moon Europa"
    prompt = f"Write a 55s viral mystery script about '{topic}'. Focus on 'What if' hooks. " \
             "Return ONLY JSON: {'title': '', 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    # Gemini 2.0 Flash is the best for logical, fast scriptwriting
    response = client_google.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(response.text.strip().replace("```json", "").replace("```", ""))

    # B. Professional Voiceover
    print("🎙️ Narrating with ElevenLabs...")
    full_script = " ".join([s['text'] for s in data['scenes']])
    voice_gen = client_eleven.text_to_speech.convert(
        text=full_script,
        voice_id="cgSgspJ2msm6clMCkdW9", # Viral Narrator Voice
        model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in voice_gen: f.write(chunk)
    
    voice_clip = AudioFileClip("voice.mp3")
    scene_dur = voice_clip.duration / len(data['scenes'])
    clips = []

    # C. Scene Creation
    for i, scene in enumerate(data['scenes']):
        img_path = get_pro_visual(scene['visual_query'], i)
        if img_path:
            clip = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            clip = apply_ken_burns(clip, scene_dur)
            clips.append(clip)
        else:
            clips.append(ColorClip(size=(1080, 1920), col=(10,10,20)).set_duration(scene_dur))

    # D. Final Render
    final_video = concatenate_videoclips(clips, method="compose").set_audio(voice_clip)
    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264")
    print("🚀 BOOM! final_short.mp4 is ready for YouTube.")

if __name__ == "__main__":
    make_viral_short()
