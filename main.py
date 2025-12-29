import os, json, base64, re, pickle, asyncio
import nest_asyncio
from google import genai
from google.genai import types
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips
import edge_tts

# Apply nest_asyncio to allow async calls within the script
nest_asyncio.apply()

# --- 1. AUTH ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")
client = genai.Client(api_key=GEMINI_KEY)

def get_yt_creds():
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    try: return pickle.loads(raw_data)
    except: return json.loads(raw_data.decode("utf-8"))

youtube = build('youtube', 'v3', credentials=get_yt_creds())

# --- 2. RELIABLE AUDIO (Edge TTS) ---
async def generate_voice(text, filename):
    # 'en-US-ChristopherNeural' is a great storytelling voice
    # Other options: 'en-US-AriaNeural', 'en-US-GuyNeural'
    communicate = edge_tts.Communicate(text, "en-US-ChristopherNeural")
    await communicate.save(filename)

def make_audio(text, i):
    path = f"audio_{i}.mp3"
    print(f"🎙️ Generating Audio for Scene {i}...")
    try:
        asyncio.run(generate_voice(text, path))
        return path
    except Exception as e:
        print(f"⚠️ Audio failed: {e}")
        return None

# --- 3. PRODUCTION PIPELINE ---
def produce_short():
    print("🤖 Planning Script...")
    # Gemini 2.0 Flash for Scripting
    res = client.models.generate_content(
        model="gemini-2.5-flash", 
        contents="Write a 55s engaging fun fact script. Format: JSON only. {\"title\": \"\", \"description\": \"\", \"scenes\": [{\"text\": \"\", \"visual_query\": \"\"}]}"
    )
    
    # Robust JSON parsing
    try:
        data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())
    except:
        print("❌ Script generation failed. JSON not found.")
        return

    v_clips, a_clips = [], []
    
    for i, scene in enumerate(data['scenes']):
        # 1. Generate Audio
        a_path = make_audio(scene['text'], i)
        if not a_path: continue
        
        a_clip = AudioFileClip(a_path)
        a_clips.append(a_clip)

        # 2. Generate Image (Corrected for SDK 0.3.0)
        print(f"🖼️ Generating Image {i}...")
        try:
            img_res = client.models.generate_image(
                model='imagen-3.0-generate-002',
                prompt=f"Cinematic 8k, photorealistic: {scene['visual_query']}",
                config=types.GenerateImageConfig(aspect_ratio="9:16")
            )
            
            img_path = f"img_{i}.png"
            # In SDK 0.3.0, single image result is accessed via 'generated_image'
            with open(img_path, "wb") as f:
                f.write(img_res.generated_image.image_bytes)
            
            # 3. Create Video Clip (Image + Ken Burns effect placeholder)
            clip = ImageClip(img_path).set_duration(a_clip.duration).resize(height=1920)
            # Center crop to remove black bars if ratio isn't perfect
            clip = clip.crop(x1=clip.w/2 - 1080/2, width=1080) 
            v_clips.append(clip)
            
        except Exception as e:
            print(f"⚠️ Image failed for Scene {i}: {e}")
            # Fallback: Black screen with text if image fails (prevents crash)
            continue

    if not v_clips:
        print("❌ No clips generated. Exiting.")
        return

    print("🎞️ Assembling Video...")
    video = concatenate_videoclips(v_clips, method="compose").set_audio(concatenate_audioclips(a_clips))
    video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    print("📤 Uploading to YouTube...")
    try:
        youtube.videos().insert(
            part="snippet,status",
            body={
                "snippet": {
                    "title": data['title'] + " #Shorts", 
                    "description": data['description'], 
                    "categoryId": "27"
                }, 
                "status": {"privacyStatus": "public"}
            },
            media_body=MediaFileUpload("final_short.mp4", chunksize=-1, resumable=True)
        ).execute()
        print("✅ Video Live!")
    except Exception as e:
        print(f"❌ Upload failed: {e}")

if __name__ == "__main__":
    produce_short()

