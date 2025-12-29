import os, json, base64, re, pickle, math, numpy, PIL.Image, wave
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

# --- 2. AUDIO GENERATION (Fixed) ---
def make_audio(text, i):
    # We use the experimental model which has the "AUDIO" modality enabled for public keys
    audio_model = "gemini-2.0-flash-exp" 
    
    try:
        print(f"🎙️ Generating Audio for Scene {i}...")
        response = client.models.generate_content(
            model=audio_model,
            contents=f"Read this text clearly and slowly as a narrator: {text}",
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Puck")
                    )
                )
            )
        )
        
        # Extract raw audio bytes
        raw_audio = response.candidates[0].content.parts[0].inline_data.data
        path = f"audio_{i}.wav"
        
        # MANUAL WAV HEADER FIX (Required for Gemini Audio)
        # Gemini sends raw PCM (24kHz, 1ch, 16-bit) -> We must wrap it in a WAV container
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)      # Mono
            wf.setsampwidth(2)      # 16-bit
            wf.setframerate(24000)  # 24kHz
            wf.writeframes(raw_audio)
            
        return path
    except Exception as e:
        print(f"⚠️ Audio failed for Scene {i}: {e}")
        return None

# --- 3. PRODUCTION PIPELINE ---
def produce_short():
    print("🤖 Planning Script...")
    # Use standard Flash for logic/scripting
    res = client.models.generate_content(
        model="gemini-2.0-flash", 
        contents="Write a 55s science mystery script. Format: JSON only. {\"title\": \"\", \"description\": \"\", \"scenes\": [{\"text\": \"\", \"visual_query\": \"\"}]}"
    )
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())
    
    v_clips, a_clips = [], []
    
    for i, scene in enumerate(data['scenes']):
        # Audio Step
        a_path = make_audio(scene['text'], i)
        if not a_path: continue # Skip scene if audio fails
        
        a_clip = AudioFileClip(a_path)
        a_clips.append(a_clip)

        # Image Step (FIXED: Singular 'generate_image')
        print(f"🖼️ Generating Image {i}...")
        try:
            img_res = client.models.generate_image(
                model='imagen-3.0-generate-002',
                prompt=f"Cinematic 8k, photorealistic: {scene['visual_query']}",
                config=types.GenerateImageConfig(aspect_ratio="9:16")
            )
            
            img_path = f"img_{i}.png"
            # Access single image result
            with open(img_path, "wb") as f:
                f.write(img_res.generated_image.image_bytes)
            
            # Create Clip
            clip = ImageClip(img_path).set_duration(a_clip.duration).resize(height=1920)
            v_clips.append(clip)
            
        except Exception as e:
            print(f"⚠️ Image failed: {e}")
            continue

    if not v_clips:
        print("❌ No clips generated. Exiting.")
        return

    print("🎞️ Assembling Video...")
    video = concatenate_videoclips(v_clips, method="compose").set_audio(concatenate_audioclips(a_clips))
    video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    print("📤 Uploading...")
    youtube.videos().insert(
        part="snippet,status",
        body={"snippet": {"title": data['title'] + " #Shorts", "description": data['description'], "categoryId": "27"}, 
              "status": {"privacyStatus": "public"}},
        media_body=MediaFileUpload("final_short.mp4", chunksize=-1, resumable=True)
    ).execute()
    print("✅ Video Live!")

if __name__ == "__main__":
    produce_short()
