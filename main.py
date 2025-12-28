import os, json, math, numpy, time, requests
from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, ColorClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip
import PIL.Image

# --- 1. INITIALIZATION ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

# The Correct Initialization for Vertex AI with an API Key
client_google = genai.Client(
    api_key=GEMINI_KEY,
    vertexai=True,
    project=PROJECT_ID,
    location="us-central1"
)

client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- 2. IMAGEN 3 VISUAL ENGINE ---
def get_pro_visual(prompt, index):
    print(f"🎨 Imagen 3: Generating Scene {index}...")
    try:
        # imagen-3.0-generate-002 is the highest quality available
        response = client_google.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic masterpiece, vertical 9:16, 8k, realistic lighting, epic composition: {prompt}",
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
        print(f"⚠️ Imagen Error: {e}")
    return None

# --- 3. VIRAL MOTION EFFECT (Ken Burns) ---
def apply_motion(clip, duration):
    w, h = 1080, 1920
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        # Smooth zoom from 1.0x to 1.15x
        zoom = 1 + (0.15 * (t / duration))
        new_size = (math.ceil(w * zoom), math.ceil(h * zoom))
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Center crop back to 1080x1920
        x = (new_size[0] - w) / 2
        y = (new_size[1] - h) / 2
        return numpy.array(img.crop([x, y, x + w, y + h]))
    return clip.fl(effect)

# --- 4. THE PRODUCTION PIPELINE ---
def create_viral_short():
    # A. Script Writing
    print("✍️ Writing viral script...")
    topic = "The most mysterious structure found on Mars"
    prompt = f"Write a 58s viral script about '{topic}'. Return ONLY JSON: " \
             "{'title': '', 'description': '', 'tags': [], 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    # Using Gemini 2.0 Flash for logic
    resp = client_google.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(resp.text.replace("```json", "").replace("```", "").strip())
    
    # B. Metadata for YouTube
    with open("metadata.json", "w") as f:
        json.dump({"title": data['title'], "desc": data['description'], "tags": data['tags']}, f)

    # C. Voiceover
    print("🎙️ Narrating with ElevenLabs...")
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_text,
        voice_id="cgSgspJ2msm6clMCkdW9", # Professional Male Narrator
        model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    audio_clip = AudioFileClip("voice.mp3")
    scene_dur = audio_clip.duration / len(data['scenes'])
    clips = []

    # D. Assembly
    for i, scene in enumerate(data['scenes']):
        img_path = get_pro_visual(scene['visual_query'], i)
        if img_path:
            # Resize and add motion
            clip = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            clip = apply_motion(clip, scene_dur)
            clips.append(clip)
        else:
            # Fallback to dark background if AI fails
            clips.append(ColorClip(size=(1080, 1920), col=(10,10,15)).set_duration(scene_dur))

    # E. Exporting
    final_video = concatenate_videoclips(clips, method="compose")
    
    # Add background music if available
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.1).set_duration(audio_clip.duration)
        final_video = final_video.set_audio(CompositeAudioClip([audio_clip, bg]))
    else:
        final_video = final_video.set_audio(audio_clip)

    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    print("🚀 Video complete: final_short.mp4")

if __name__ == "__main__":
    create_viral_short()
