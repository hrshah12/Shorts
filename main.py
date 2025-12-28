import os, json, math, numpy, time
from google import genai
from google.genai import types
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, CompositeAudioClip, ColorClip
import PIL.Image

# --- 1. SETUP ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

# Use Standard Mode (supports API Key)
client_google = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

def get_pro_visual(prompt, index):
    print(f"🎨 Generating Imagen 3 for Scene {index}...")
    try:
        # Standard API still supports Imagen 3
        response = client_google.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic, 8k, photorealistic, vertical 9:16: {prompt}",
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="9:16"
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

def apply_motion(clip, duration):
    w, h = 1080, 1920
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.12 * (t / duration)) # Subtle 12% zoom
        new_size = (math.ceil(w * zoom), math.ceil(h * zoom))
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x = (new_size[0] - w) / 2
        y = (new_size[1] - h) / 2
        return numpy.array(img.crop([x, y, x + w, y + h]))
    return clip.fl(effect)

def produce_video():
    # A. Script
    print("✍️ Writing script...")
    topic = "The Mystery of the Siberian Door to the Underworld"
    prompt = f"Write a 55s viral mystery script about {topic}. Return ONLY JSON: " \
             "{'title': '', 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    response = client_google.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    # Clean the response text for JSON loading
    clean_json = response.text.strip().replace("```json", "").replace("```", "")
    data = json.loads(clean_json)

    # B. Voice
    print("🎙️ Creating voiceover...")
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_data = client_eleven.text_to_speech.convert(
        text=full_text,
        voice_id="cgSgspJ2msm6clMCkdW9",
        model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_data: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    scene_dur = voice.duration / len(data['scenes'])
    clips = []

    # C. Visuals
    for i, scene in enumerate(data['scenes']):
        img_path = get_pro_visual(scene['visual_query'], i)
        if img_path:
            clip = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            clip = apply_motion(clip, scene_dur)
            clips.append(clip)
        else:
            clips.append(ColorClip(size=(1080, 1920), col=(0,0,0)).set_duration(scene_dur))

    # D. Render
    final = concatenate_videoclips(clips, method="compose").set_audio(voice)
    final.write_videofile("final_short.mp4", fps=24, codec="libx264")
    print("🚀 Video Created Successfully!")

if __name__ == "__main__":
    produce_video()
