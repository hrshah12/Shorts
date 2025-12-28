import os, json, time, random, numpy as np
from google import genai
from google.genai import types, errors
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, TextClip, CompositeVideoClip, CompositeAudioClip, ColorClip
import PIL.Image

# --- 1. CONFIG & AUTH ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

client_google = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- 2. THE SCRIPT GENERATOR (WITH FALLBACK) ---
def get_viral_content(topic):
    """Generates a mystery script using available models to avoid 429 errors."""
    prompt = f"Write a 55s viral mystery script about {topic}. Focus on suspense. " \
             "Return ONLY JSON: {'title': '', 'description': '', 'tags': [], 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    # Tiered Fallback: Try 2.0 Flash first, then 1.5 Flash
    for model_name in ["gemini-2.0-flash-lite", "gemini-3-pro-preview"]:
        for attempt in range(3):
            try:
                print(f"📡 Requesting content from {model_name}...")
                response = client_google.models.generate_content(model=model_name, contents=prompt)
                clean_json = response.text.strip().replace("```json", "").replace("```", "")
                return json.loads(clean_json)
            except errors.ClientError as e:
                if "429" in str(e):
                    wait_time = 45 + random.randint(5, 15)
                    print(f"⚠️ Quota hit. Sleeping {wait_time}s...")
                    time.sleep(wait_time)
                else: raise e
    return None

# --- 3. IMAGEN 3 VISUALS ---
def get_visual(prompt, i):
    try:
        response = client_google.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic masterpiece, vertical 9:16, 8k, hyper-realistic: {prompt}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        path = f"scene_{i}.png"
        with open(path, "wb") as f:
            f.write(response.generated_images[0].image.image_bytes)
        return path
    except Exception as e:
        print(f"⚠️ Image Error: {e}")
        return None

# --- 4. DYNAMIC CAPTION ENGINE ---
def create_dynamic_captions(text, duration, size=(1080, 1920)):
    words = text.split()
    word_dur = duration / len(words)
    clips = []
    for i, word in enumerate(words):
        txt = TextClip(
            word.upper(), fontsize=110, color='yellow' if i % 2 == 0 else 'white',
            font='Arial-Bold', stroke_color='black', stroke_width=2,
            method='caption', size=(size[0]*0.8, None)
        ).set_start(i * word_dur).set_duration(word_dur).set_position('center')
        clips.append(txt)
    return clips

# --- 5. YOUTUBE UPLOADER ---
def upload_to_youtube(file_path, metadata):
    try:
        creds = Credentials.from_authorized_user_info(json.loads(TOKEN_JSON))
        youtube = build('youtube', 'v3', credentials=creds)
        body = {
            'snippet': {
                'title': metadata['title'][:100],
                'description': f"{metadata['description']}\n\n#shorts #ai #mystery",
                'tags': metadata['tags'] + ['shorts', 'viral'],
                'categoryId': '22'
            },
            'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}
        }
        insert_request = youtube.videos().insert(
            part=','.join(body.keys()), body=body,
            media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
        )
        response = insert_request.execute()
        print(f"✅ Success! Video ID: {response['id']}")
    except Exception as e:
        print(f"❌ Upload Failed: {e}")

# --- 6. MAIN PRODUCTION ---
def produce_viral_short():
    topic = "The Mystery of the Door to the Underworld"
    data = get_viral_content(topic)
    if not data: return print("❌ Quota exhausted.")

    # Audio
    full_text = " ".join([s['text'] for s in data['scenes']])
    voice_stream = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in voice_stream: f.write(chunk)
    
    audio = AudioFileClip("voice.mp3")
    scene_dur = audio.duration / len(data['scenes'])
    final_clips = []

    # Visuals & Captions
    for i, scene in enumerate(data['scenes']):
        img_path = get_visual(scene['visual_query'], i)
        if img_path:
            base = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            captions = create_dynamic_captions(scene['text'], scene_dur)
            final_clips.append(CompositeVideoClip([base] + captions))
        else:
            final_clips.append(ColorClip(size=(1080,1920), col=(0,0,0)).set_duration(scene_dur))

    # Render
    final_path = "final_short.mp4"
    final = concatenate_videoclips(final_clips, method="compose").set_audio(audio)
    final.write_videofile(final_path, fps=24, codec="libx264")
    
    upload_to_youtube(final_path, data)

if __name__ == "__main__":
    produce_viral_short()


