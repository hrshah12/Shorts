import os, json, math, numpy, time
from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, ColorClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip
import PIL.Image

# --- 1. CONFIGURATION & CLIENTS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

# Initialize Vertex AI Client for Imagen 3
client_google = genai.Client(
    api_key=GEMINI_KEY,
    vertexai=True,
    project=PROJECT_ID,
    location="us-central1"
)

client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- 2. THE VISUAL ENGINE (IMAGEN 3) ---
def get_pro_visual(prompt, index):
    print(f"🎨 Imagen 3: Generating Scene {index}...")
    try:
        # We use imagen-3.0-generate-002 for the highest possible quality
        response = client_google.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic masterpiece, 8k, hyper-realistic, vertical 9:16, volumetric lighting: {prompt}",
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="9:16",
                person_generation="ALLOW_ADULT",
                safety_filter_level="BLOCK_ONLY_HIGH"
            )
        )
        if response.generated_images:
            path = f"scene_{index}.png"
            with open(path, "wb") as f:
                f.write(response.generated_images[0].image.image_bytes)
            return path
    except Exception as e:
        print(f"⚠️ Visual Error: {e}")
    return None

# --- 3. KEN BURNS ANIMATION (MoviePy 1.0.3 Fix) ---
def apply_motion(clip, duration):
    """Adds a slow cinematic zoom-in effect to static images."""
    w, h = 1080, 1920
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        # Zoom from 100% to 115%
        zoom = 1 + (0.15 * (t / duration))
        new_size = (math.ceil(w * zoom), math.ceil(h * zoom))
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Re-center the crop
        x = (new_size[0] - w) / 2
        y = (new_size[1] - h) / 2
        return numpy.array(img.crop([x, y, x + w, y + h]))
    return clip.fl(effect)

# --- 4. MAIN PRODUCTION PIPELINE ---
def create_viral_short():
    # A. SCRIPT GENERATION
    print("✍️ Drafting viral script...")
    topic = "The most terrifying space anomalies ever discovered"
    prompt = f"Write a 55s viral MrBeast-style script about '{topic}'. Return ONLY JSON: " \
             "{'title': '', 'description': '', 'tags': [], 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    response = client_google.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(response.text.replace("```json", "").replace("```", "").strip())
    
    # B. SAVE METADATA (For YouTube Uploader)
    with open("metadata.json", "w") as f:
        json.dump({
            "title": data['title'],
            "description": data['description'],
            "tags": data['tags'] + ["Shorts", "AI", "Space"]
        }, f)

    # C. VOICE GENERATION (ElevenLabs)
    print("🎙️ Generating narration...")
    full_script = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_script,
        voice_id="cgSgspJ2msm6clMCkdW9", # Professional Narrator
        model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    scene_dur = voice.duration / len(data['scenes'])
    clips = []

    # D. SCENE ASSEMBLY
    for i, scene in enumerate(data['scenes']):
        img_path = get_pro_visual(scene['visual_query'], i)
        if img_path:
            clip = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            clip = apply_motion(clip, scene_dur)
        else:
            clip = ColorClip(size=(1080, 1920), col=(20, 20, 30)).set_duration(scene_dur)
        clips.append(clip)

    # E. FINAL RENDER
    final_video = concatenate_videoclips(clips, method="compose")
    
    # Add Background Music if background.mp3 exists
    if os.path.exists("background.mp3"):
        bg_music = AudioFileClip("background.mp3").volumex(0.1).set_duration(voice.duration)
        final_video = final_video.set_audio(CompositeAudioClip([voice, bg_music]))
    else:
        final_video = final_video.set_audio(voice)

    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    print("🔥 BOOM! Video ready: final_short.mp4")

if __name__ == "__main__":
    create_viral_short()
