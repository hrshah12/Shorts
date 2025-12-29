import os, json, base64, re, pickle, math, numpy, PIL.Image, io
from google import genai
from google.genai import types
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips, CompositeAudioClip

# --- 1. AUTH & CLIENTS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")

# Simplified client: No Service Account JSON needed
client = genai.Client(api_key=GEMINI_KEY)

def get_yt_creds():
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    try: return pickle.loads(raw_data)
    except: return json.loads(raw_data.decode("utf-8"))

youtube = build('youtube', 'v3', credentials=get_yt_creds())

# --- 2. THE SIMPLE NATIVE TTS (Voice: Puck) ---
def make_audio(text, i):
    print(f"🎙️ Gemini speaking scene {i}...")
    response = client.models.generate_content(
        model="gemini-2.5-flash-tts",
        contents=f"Read this as a gripping documentary narrator: {text}",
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
    return path

# --- 3. CINEMATIC KEN BURNS EFFECT ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.15 * (t / duration)) # 15% smooth zoom
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x = (new_size[0] - 1080) / 2
        y = (new_size[1] - 1920) / 2
        return numpy.array(img.crop([x, y, x + 1080, y + 1920]))
    return clip.fl(effect)

# --- 4. PRODUCTION PIPELINE ---
def produce_short():
    print("🤖 Generating Science Mystery Script...")
    prompt = "Write a 55s science mystery script. Format: JSON only. {\"title\": \"\", \"description\": \"\", \"scenes\": [{\"text\": \"\", \"visual_query\": \"\"}]}"
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())
    
    v_clips, a_clips = [], []
    
    for i, scene in enumerate(data['scenes']):
        print(f"🎬 Scene {i+1}...")
        a_path = make_audio(scene['text'], i)
        a_clip = AudioFileClip(a_path)
        a_clips.append(a_clip)

        # Imagen 3 Generation
        img_res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic 8k, photorealistic: {scene['visual_query']}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: f.write(img_res.generated_images[0].image.image_bytes)
        
        clip = ImageClip(img_path).set_duration(a_clip.duration).resize(height=1920)
        v_clips.append(apply_ken_burns(clip, a_clip.duration))

    final_audio = concatenate_audioclips(a_clips)
    video = concatenate_videoclips(v_clips, method="compose").set_audio(final_audio)
    video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    print("📤 Uploading...")
    youtube.videos().insert(
        part="snippet,status",
        body={"snippet": {"title": data['title'] + " #Shorts", "description": data['description'], "categoryId": "27"}, 
              "status": {"privacyStatus": "public"}},
        media_body=MediaFileUpload("final_short.mp4", chunksize=-1, resumable=True)
    ).execute()
    print("✅ Success!")

if __name__ == "__main__":
    produce_short()

