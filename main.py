import os, json, math, numpy, time
from google import genai
from google.genai import types, errors
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, ColorClip
import PIL.Image

# --- 1. SETUP ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")

client_google = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# List of models to try in order of preference
MODEL_FALLBACKS = [
    "gemini-2.0-flash",       # Best
    "gemini-2.5-flash",       # High quality
    "gemini-2.5-flash-lite",  # High quota
    "gemini-1.5-flash"        # Old reliable
]

# --- 2. RESILIENT CONTENT GENERATOR ---
def generate_with_fallback(prompt):
    """Loops through models until one works or all quotas are exhausted."""
    for model_name in MODEL_FALLBACKS:
        try:
            print(f"📡 Attempting with {model_name}...")
            response = client_google.models.generate_content(
                model=model_name, 
                contents=prompt
            )
            # Clean and parse JSON
            text = response.text.strip().replace("```json", "").replace("```", "")
            return json.loads(text)
        except errors.ClientError as e:
            if "429" in str(e):
                print(f"⚠️ {model_name} quota hit. Switching...")
                continue # Try next model
            print(f"❌ Error with {model_name}: {e}")
    raise Exception("🔥 All Gemini models are currently out of quota.")

# --- 3. IMAGEN 3 VISUALS ---
def get_pro_visual(prompt, index):
    print(f"🎨 Imagen 3: Scene {index}...")
    try:
        # Note: Imagen 3 usually shares a separate quota
        response = client_google.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic, vertical 9:16, 8k, photorealistic: {prompt}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        if response.generated_images:
            path = f"scene_{index}.png"
            with open(path, "wb") as f:
                f.write(response.generated_images[0].image.image_bytes)
            return path
    except Exception as e:
        print(f"⚠️ Image Error: {e}")
    return None

# --- 4. PRODUCTION ---
def produce_video():
    # A. Scripting (Using fallback loop)
    topic = "The Mystery of the Siberian Door to the Underworld"
    script_prompt = f"Write a 55s viral mystery script about {topic}. Return ONLY JSON: " \
                    "{'title': '', 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    data = generate_with_fallback(script_prompt)

    # B. Voiceover (ElevenLabs)
    print("🎙️ Generating Voiceover...")
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_stream = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_stream: f.write(chunk)
    
    voice = AudioFileClip("voice.mp3")
    scene_dur = voice.duration / len(data['scenes'])
    clips = []

    # C. Assembly
    for i, scene in enumerate(data['scenes']):
        img_path = get_pro_visual(scene['visual_query'], i)
        if img_path:
            # Add simple zoom motion
            clip = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            clips.append(clip)
        else:
            clips.append(ColorClip(size=(1080, 1920), col=(0,0,0)).set_duration(scene_dur))

    # D. Render
    final = concatenate_videoclips(clips, method="compose").set_audio(voice)
    final.write_videofile("final_short.mp4", fps=24)
    print("✅ Video Done!")

if __name__ == "__main__":
    produce_video()
