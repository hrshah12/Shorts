import os, json, math, numpy, time
from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, ColorClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip
import PIL.Image

# --- 1. CONFIGURATION ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

# INITIALIZATION FIX: 
# This is the "Express Mode" for Vertex AI. 
# It unlocks Imagen 3 using your API key without causing the "Mutually Exclusive" error.
client_google = genai.Client(api_key=GEMINI_KEY, vertexai=True)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- 2. IMAGEN 3 ENGINE ---
def get_pro_visual(prompt, index):
    print(f"🎨 Imagen 3: Generating Scene {index}...")
    try:
        # We use model-002 for the highest fidelity
        response = client_google.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic masterpiece, vertical 9:16, 8k resolution, realistic lighting, epic wide shot: {prompt}",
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

# --- 3. VIRAL MOTION (Ken Burns Effect) ---
def apply_ken_burns(clip, duration):
    """Slowly zooms into the image to increase retention."""
    w, h = 1080, 1920
    def frame_transform(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        # 15% zoom over the duration of the clip
        zoom = 1 + (0.15 * (t / duration))
        new_size = (math.ceil(w * zoom), math.ceil(h * zoom))
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Re-center
        x = (new_size[0] - w) / 2
        y = (new_size[1] - h) / 2
        return numpy.array(img.crop([x, y, x + w, y + h]))
    return clip.fl(frame_transform)

# --- 4. PRODUCTION PIPELINE ---
def create_viral_short():
    print("✍️ Generating High-Retention Script...")
    topic = "The most mysterious structures found on Mars"
    
    # Prompting for a MrBeast-style fast-paced hook
    prompt = f"Write a 55s viral documentary script about '{topic}'. Focus on mystery and big hooks. " \
             "Return ONLY JSON: {'title': '', 'description': '', 'tags': [], 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    response = client_google.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(response.text.replace("```json", "").replace("```", "").strip())
    
    # Save Metadata for uploader
    with open("metadata.json", "w") as f:
        json.dump(data, f)

    print("🎙️ Generating AI Narration...")
    full_voice_text = " ".join([s['text'] for s in data['scenes']])
    audio_stream = client_eleven.text_to_speech.convert(
        text=full_voice_text,
        voice_id="cgSgspJ2msm6clMCkdW9", # Professional Male Narration
        model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_stream: f.write(chunk)
    
    voice_clip = AudioFileClip("voice.mp3")
    scene_duration = voice_clip.duration / len(data['scenes'])
    clips = []

    print(f"🎥 Assembling {len(data['scenes'])} scenes...")
    for i, scene in enumerate(data['scenes']):
        img_path = get_pro_visual(scene['visual_query'], i)
        if img_path:
            clip = ImageClip(img_path).set_duration(scene_duration).resize(height=1920)
            clip = apply_ken_burns(clip, scene_duration)
            clips.append(clip)
        else:
            clips.append(ColorClip(size=(1080, 1920), col=(10, 10, 20)).set_duration(scene_duration))

    # Final Composite
    final_video = concatenate_videoclips(clips, method="compose")
    
    # Optional Background Music
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.15).set_duration(voice_clip.duration)
        final_video = final_video.set_audio(CompositeAudioClip([voice_clip, bg]))
    else:
        final_video = final_video.set_audio(voice_clip)

    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    print("🔥 BOOM! Video ready: final_short.mp4")

if __name__ == "__main__":
    create_viral_short()
