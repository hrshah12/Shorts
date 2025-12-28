import os, json, time, math, numpy, random
from google import genai
from google.genai import types, errors
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, ColorClip
import PIL.Image

# --- 1. INITIALIZATION ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON") # Your OAuth2 Refresh Token from GitHub Secrets

client_google = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- 2. YOUTUBE UPLOADER ---
def upload_to_youtube(file_path, metadata):
    try:
        creds = Credentials.from_authorized_user_info(json.loads(TOKEN_JSON))
        youtube = build('youtube', 'v3', credentials=creds)
        
        body = {
            'snippet': {
                'title': metadata['title'][:100], # YouTube limit
                'description': f"{metadata['description']}\n\n#shorts #ai #mystery #space",
                'tags': metadata['tags'] + ['shorts', 'viral'],
                'categoryId': '22' # People & Blogs
            },
            'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}
        }
        
        print(f"⬆️ Uploading '{metadata['title']}'...")
        insert_request = youtube.videos().insert(
            part=','.join(body.keys()),
            body=body,
            media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
        )
        
        response = insert_request.execute()
        print(f"✅ Video Uploaded! ID: {response['id']}")
    except Exception as e:
        print(f"❌ YouTube Upload Failed: {e}")

# --- 3. RESILIENT GENERATION ---
def get_viral_content():
    topics = ["Ancient civilizations in Antarctica", "The dark side of the Moon mystery", "Deep sea anomalies"]
    prompt = f"Write a 55s viral mystery script about {random.choice(topics)}. Return ONLY JSON: " \
             "{'title': '', 'description': '', 'tags': [], 'scenes': [{'text': '', 'visual_query': ''}]}"
    
    # Attempting with Gemini 3 Flash (Latest 2025 Model)
    for model in ["gemini-3-flash-preview", "gemini-2.5-flash"]:
        try:
            res = client_google.models.generate_content(model=model, contents=prompt)
            return json.loads(res.text.strip().replace("```json", "").replace("```", ""))
        except Exception as e:
            print(f"⚠️ {model} failed, trying next...")
            time.sleep(5)
    return None

def get_visual(prompt, i):
    try:
        # Using Gemini 3 Pro Image (Best quality in 2025)
        response = client_google.models.generate_images(
            model='gemini-3-pro-image-preview',
            prompt=f"Cinematic 8k, vertical 9:16, masterpiece: {prompt}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        path = f"scene_{i}.png"
        with open(path, "wb") as f:
            f.write(response.generated_images[0].image.image_bytes)
        return path
    except: return None

# --- 4. PRODUCTION ENGINE ---
def run_pipeline():
    # A. Content
    data = get_viral_content()
    if not data: return

    # B. Audio
    full_text = " ".join([s['text'] for s in data['scenes']])
    voice_stream = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in voice_stream: f.write(chunk)
    
    audio = AudioFileClip("voice.mp3")
    scene_dur = audio.duration / len(data['scenes'])
    clips = []

    # C. Visuals & Motion
    for i, scene in enumerate(data['scenes']):
        img_path = get_visual(scene['visual_query'], i)
        if img_path:
            clip = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            # Add subtle zoom motion for retention
            clip = clip.fl(lambda gf, t: numpy.array(PIL.Image.fromarray(gf(t)).resize(
                (int(1080*(1+0.1*t/scene_dur)), int(1920*(1+0.1*t/scene_dur)))
            ).crop((0,0,1080,1920))))
            clips.append(clip)
        else:
            clips.append(ColorClip(size=(1080, 1920), col=(0,0,0)).set_duration(scene_dur))

    # D. Render & Upload
    final_video_path = "final_short.mp4"
    final = concatenate_videoclips(clips, method="compose").set_audio(audio)
    final.write_videofile(final_video_path, fps=24, codec="libx264")
    
    upload_to_youtube(final_video_path, data)

if __name__ == "__main__":
    run_pipeline()
