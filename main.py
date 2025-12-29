import os
import json
import base64
import re
import pickle
from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import (ImageClip, AudioFileClip, concatenate_videoclips, 
                            concatenate_audioclips, CompositeAudioClip)
from moviepy.audio.fx.all import volumex

# --- 1. CONFIGURATION ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")

def get_yt_creds():
    if not TOKEN_JSON_B64:
        raise ValueError("❌ TOKEN_JSON secret is empty!")
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    try:
        return pickle.loads(raw_data)
    except Exception:
        try:
            yt_info = json.loads(raw_data.decode("utf-8"))
            return Credentials.from_authorized_user_info(yt_info)
        except Exception as e:
            raise ValueError(f"❌ Token Decode Failed: {e}")

# Initialize Clients
client = genai.Client(api_key=GEMINI_KEY)
yt_creds = get_yt_creds()
youtube = build('youtube', 'v3', credentials=yt_creds)

# --- 2. CORE FUNCTIONS ---

def make_audio(text, i):
    """Generates speech using Gemini 2.0 Multimodal Audio."""
    tone = "spooky" if "[SPOOKY]" in text.upper() else "storyteller" if "[STORYTELLER]" in text.upper() else "mysterious"
    clean_text = re.sub(r"\[.*?\]", "", text).strip()
    
    print(f"🎙️ AI Narrating ({tone}): {clean_text[:30]}...")
    res = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=f"Narrate this in a {tone} cinematic voice. Response format: AUDIO. Text: {clean_text}",
        config=types.GenerateContentConfig(response_modalities=["AUDIO"])
    )
    
    path = f"audio_{i}.wav"
    audio_b64 = res.candidates[0].content.parts[0].inline_data.data
    with open(path, "wb") as f:
        f.write(base64.b64decode(audio_b64))
    return path

def upload_to_youtube(file_path, metadata):
    print("📤 Uploading to YouTube...")
    body = {
        'snippet': {
            'title': (metadata.get('title', 'AI Mystery') + " #shorts")[:100],
            'description': metadata.get('description', 'Automated AI Content'),
            'tags': ['shorts', 'mystery', 'ai'],
            'categoryId': '22'
        },
        'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}
    }
    youtube.videos().insert(
        part=','.join(body.keys()), body=body,
        media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
    ).execute()

def produce_short():
    print("🤖 Generating Script...")
    prompt = ("Write a 50s mystery script. Return ONLY JSON: "
              '{"title": "string", "description": "string", "scenes": [{"text": "[SPOOKY] text", "visual_query": "prompt"}]}')
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    
    json_match = re.search(r'\{.*\}', res.text, re.DOTALL)
    data = json.loads(json_match.group())
    scenes = data.get('scenes', [])

    v_clips, a_clips = [], []
    for i, scene in enumerate(scenes):
        a_path = make_audio(scene.get('text', ''), i)
        voice_clip = AudioFileClip(a_path)
        a_clips.append(voice_clip)

        img_res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Vertical 9:16, cinematic: {scene.get('visual_query', 'mystery')}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: f.write(img_res.generated_images[0].image.image_bytes)
        v_clips.append(ImageClip(img_path).set_duration(voice_clip.duration).resize(height=1920))

    print("🎵 Mixing Audio & Ducking...")
    voice_final = concatenate_audioclips(a_clips)
    if os.path.exists("background.mp3"):
        bg_music = AudioFileClip("background.mp3").volumex(0.15).set_duration(voice_final.duration)
        final_audio = CompositeAudioClip([bg_music, voice_final])
    else:
        final_audio = voice_final

    print("🎞️ Rendering Final Video...")
    video = concatenate_videoclips(v_clips, method="compose").set_audio(final_audio)
    video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    upload_to_youtube("final_short.mp4", data)
    print("✅ Process Completed!")

if __name__ == "__main__":
    produce_short()
