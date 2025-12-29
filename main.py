import os
import json
import base64
import wave
import re
import pickle
from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips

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
    """Generates audio with error handling for empty text."""
    tone = "spooky" if "[SPOOKY]" in text.upper() else "storyteller" if "[STORYTELLER]" in text.upper() else "mysterious"
    clean_text = re.sub(r"\[.*?\]", "", text).strip()
    
    if not clean_text:
        clean_text = "..." # Fallback for empty scene text

    res = client.models.generate_content(
        model="gemini-2.5-flash-tts",
        contents=f"Narrate this in a {tone} cinematic voice: {clean_text}",
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede")
                )
            )
        )
    )
    
    path = f"audio_{i}.wav"
    audio_bytes = res.candidates[0].content.parts[0].inline_data.data
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(24000)
        wf.writeframes(audio_bytes)
    return path

def produce_short():
    print("🤖 Generating Script...")
    # More explicit prompt to force correct JSON keys
    prompt = (
        "Write a 50s mystery script. Return ONLY a JSON object with this exact structure: "
        '{"title": "string", "description": "string", "scenes": [{"text": "[TONE] text", "visual_query": "prompt"}]}'
    )
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    
    # Robust JSON extraction
    raw_text = res.text.strip()
    json_match = re.search(r'\{.*\}', raw_text, re.DOTALL)
    if not json_match:
        raise ValueError(f"Could not find JSON in AI response: {raw_text}")
    
    data = json.loads(json_match.group())

    # Ensure 'scenes' exists
    scenes = data.get('scenes', data.get('script', []))
    if not scenes:
        raise KeyError("The AI failed to generate a list of 'scenes'.")

    v_clips, a_clips = [], []

    for i, scene in enumerate(scenes):
        # SAFELY get 'text' and 'visual_query'
        scene_text = scene.get('text', scene.get('content', '...'))
        visual_prompt = scene.get('visual_query', scene.get('visual', 'Atmospheric mystery'))
        
        print(f"🎬 Processing Scene {i+1}: {scene_text[:30]}...")
        
        # Audio
        a_path = make_audio(scene_text, i)
        audio = AudioFileClip(a_path)
        a_clips.append(audio)

        # Visuals
        img_res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Vertical 9:16, cinematic, 8k, hyper-realistic: {visual_prompt}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: 
            f.write(img_res.generated_images[0].image.image_bytes)
        
        v_clips.append(ImageClip(img_path).set_duration(audio.duration).resize(height=1920))

    print("🎞️ Rendering Final Video...")
    final_audio = concatenate_audioclips(a_clips)
    final_video = concatenate_videoclips(v_clips, method="compose").set_audio(final_audio)
    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    # Metadata for upload
    metadata = {
        'title': data.get('title', 'AI Mystery'),
        'description': data.get('description', 'AI Generated Short'),
        'tags': data.get('tags', [])
    }
    
    # (Assuming upload_to_youtube function is defined as before)
    # upload_to_youtube("final_short.mp4", metadata)
    print("✅ All Done!")

if __name__ == "__main__":
    try:
        produce_short()
    except Exception as e:
        print(f"❌ CRITICAL ERROR: {str(e)}")
        import traceback
        traceback.print_exc() # This will help us see exactly where it fails
        exit(1)
