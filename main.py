import os, json, base64, re, pickle, math, numpy, PIL.Image, io
from google import genai
from google.genai import types
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips

# --- 1. AUTH ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")
client = genai.Client(api_key=GEMINI_KEY)

def get_yt_creds():
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    try: return pickle.loads(raw_data)
    except: return json.loads(raw_data.decode("utf-8"))

youtube = build('youtube', 'v3', credentials=get_yt_creds())

# --- 2. MULTI-MODEL TESTING LOOP FOR AUDIO ---
def make_audio(text, i):
    # Models to test for Native TTS (in order of preference)
    test_models = [
        "gemini-2.5-flash-preview-tts",
        "gemini-2.5-flash",
        "gemini-2.0-flash"
    ]
    
    for model_id in test_models:
        try:
            print(f"🎙️ Trying Audio with {model_id} (Scene {i})...")
            response = client.models.generate_content(
                model=model_id,
                contents=f"Read this as a gripping narrator: {text}",
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Puck")
                        )
                    )
                )
            )
            audio_bytes = response.candidates[0].content.parts[0].inline_data.data
            path = f"audio_{i}.wav"
            with open(path, "wb") as f: f.write(audio_bytes)
            print(f"✅ Success with {model_id}")
            return path
        except Exception as e:
            print(f"❌ {model_id} failed: {str(e)[:50]}...")
            continue
            
    raise RuntimeError("🚨 All audio models failed. Check if Native Audio is enabled for your API Key.")

# --- 3. MULTI-MODEL TESTING FOR SCRIPT ---
def generate_script(prompt):
    script_models = ["gemini-2.0-flash", "gemini-1.5-flash"]
    for model_id in script_models:
        try:
            print(f"🤖 Planning Script with {model_id}...")
            res = client.models.generate_content(model=model_id, contents=prompt)
            # Find JSON in the response
            match = re.search(r'\{.*\}', res.text, re.DOTALL)
            if match:
                return json.loads(match.group())
        except:
            continue
    raise RuntimeError("🚨 Script generation failed on all models.")

# --- 4. PRODUCTION PIPELINE ---
def produce_short():
    prompt = "Write a 55s science mystery script. Format: JSON only. {\"title\": \"\", \"description\": \"\", \"scenes\": [{\"text\": \"\", \"visual_query\": \"\"}]}"
    data = generate_script(prompt)
    
    v_clips, a_clips = [], []
    for i, scene in enumerate(data['scenes']):
        a_path = make_audio(scene['text'], i)
        a_clip = AudioFileClip(a_path)
        a_clips.append(a_clip)

        # Imagen 3 Generation (Standard for all models)
        img_res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic 8k: {scene['visual_query']}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: f.write(img_res.generated_images[0].image.image_bytes)
        
        # Simple Resize and Ken Burns
        clip = ImageClip(img_path).set_duration(a_clip.duration).resize(height=1920)
        v_clips.append(clip) # Simplified for testing

    video = concatenate_videoclips(v_clips, method="compose").set_audio(concatenate_audioclips(a_clips))
    video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    # YouTube Upload
    youtube.videos().insert(
        part="snippet,status",
        body={"snippet": {"title": data['title'] + " #Shorts", "description": data['description'], "categoryId": "27"}, 
              "status": {"privacyStatus": "public"}},
        media_body=MediaFileUpload("final_short.mp4", chunksize=-1, resumable=True)
    ).execute()
    print("🚀 Video Live on YouTube!")

if __name__ == "__main__":
    produce_short()
