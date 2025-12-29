import os, json, base64, wave, re
from google import genai
from google.genai import types
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips
import pickle

# --- 1. CONFIG & AUTH ---
GEMINI_KEY = os.getenv("GEMINI_KEY")      # Raw API Key from AI Studio
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")   # Still Base64 for YouTube
LOCATION = "us-central1"

def get_yt_creds():
    if not TOKEN_JSON_B64:
        raise ValueError("❌ TOKEN_JSON secret is empty!")
    
    # Decode the Base64 back into raw bytes
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    
    try:
        # Try loading as Pickle first (common for Google Auth tokens)
        creds = pickle.loads(raw_data)
        print("✅ Authenticated using Pickle format")
        return creds
    except Exception:
        try:
            # Fallback to JSON if Pickle fails
            yt_info = json.loads(raw_data.decode("utf-8"))
            print("✅ Authenticated using JSON format")
            return Credentials.from_authorized_user_info(yt_info)
        except Exception as e:
            raise ValueError(f"❌ Failed to decode token as Pickle or JSON: {e}")

# --- 2. THE ENGINE ---
def make_audio(text, i):
    tone = "spooky" if "[SPOOKY]" in text else "storyteller" if "[STORYTELLER]" in text else "mysterious"
    clean_text = re.sub(r"\[.*?\]", "", text).strip()
    
    # Using the native Gemini 2.5 TTS
    res = client.models.generate_content(
        model="gemini-2.5-flash-tts",
        contents=f"Narrate this in a {tone} cinematic narrator voice: {clean_text}",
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

def upload_video(file_path, metadata):
    print("📤 Uploading to YouTube...")
    body = {
        'snippet': {
            'title': metadata.get('title', 'AI Mystery Short')[:100],
            'description': f"{metadata.get('description', '')}\n\n#shorts #mystery #ai",
            'tags': metadata.get('tags', []) + ['shorts'],
            'categoryId': '22'
        },
        'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False}
    }
    youtube.videos().insert(
        part=','.join(body.keys()),
        body=body,
        media_body=MediaFileUpload(file_path, chunksize=-1, resumable=True)
    ).execute()

def produce_short():
    # 1. Generate Script
    prompt = "Write a 50s mystery script with [SPOOKY] or [STORYTELLER] tags. Return ONLY JSON."
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(res.text.strip().replace("```json", "").replace("```", ""))

    v_clips, a_clips = [], []

    for i, scene in enumerate(data['scenes']):
        # 2. Audio & Visuals
        a_path = make_audio(scene['text'], i)
        audio = AudioFileClip(a_path)
        a_clips.append(audio)

        img_res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=scene['visual_query'],
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: f.write(img_res.generated_images[0].image.image_bytes)
        
        v_clips.append(ImageClip(img_path).set_duration(audio.duration).resize(height=1920))

    # 3. Final Render
    final_audio = concatenate_audioclips(a_clips)
    final_video = concatenate_videoclips(v_clips, method="compose").set_audio(final_audio)
    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264")
    
    upload_video("final_short.mp4", data)
    print("✅ Success: Short Uploaded!")

if __name__ == "__main__":
    produce_short()

