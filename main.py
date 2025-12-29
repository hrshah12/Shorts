import os, json, base64, re, pickle, math, numpy, PIL.Image, io
from google import genai
from google.genai import types
from google.cloud import texttospeech
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips, CompositeAudioClip

# --- 1. AUTH & CLIENTS ---
GCP_JSON = os.getenv("GCP_SERVICE_ACCOUNT_JSON")
TOKEN_JSON_B64 = os.getenv("TOKEN_JSON")

if not GCP_JSON:
    raise ValueError("❌ GCP_SERVICE_ACCOUNT_JSON is missing from GitHub Secrets!")

# Setup Google Cloud Auth
info = json.loads(GCP_JSON)
creds = service_account.Credentials.from_service_account_info(info)

# Clients
client = genai.Client(vertexai=True, project=info['project_id'], location="us-central1", credentials=creds)
tts_client = texttospeech.TextToSpeechClient(credentials=creds)

def get_yt_creds():
    raw_data = base64.b64decode(TOKEN_JSON_B64)
    try: return pickle.loads(raw_data)
    except: return Credentials.from_authorized_user_info(json.loads(raw_data.decode("utf-8")))

youtube = build('youtube', 'v3', credentials=get_yt_creds())

# --- 2. CINEMATIC EFFECTS ---
def apply_ken_burns(clip, duration):
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        zoom = 1 + (0.15 * (t / duration)) # 15% zoom
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x = (new_size[0] - 1080) / 2
        y = (new_size[1] - 1920) / 2
        img = img.crop([x, y, x + 1080, y + 1920])
        return numpy.array(img)
    return clip.fl(effect)

# --- 3. THE STUDIO PIPELINE ---
def make_audio(text, i):
    input_text = texttospeech.SynthesisInput(text=text)
    voice = texttospeech.VoiceSelectionParams(language_code="en-US", name="en-US-Studio-O")
    audio_config = texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3, speaking_rate=0.88, pitch=-1.5)
    response = tts_client.synthesize_speech(input=input_text, voice=voice, audio_config=audio_config)
    path = f"audio_{i}.mp3"; 
    with open(path, "wb") as out: out.write(response.audio_content)
    return path

def produce_short():
    print("🤖 Generating Science Mystery Script...")
    prompt = (
        "Act as a Documentary Director. Write a 55s script about a mind-bending science mystery. "
        "The first sentence must be a gripping hook. The final sentence must lead perfectly back to the first. "
        "Format: JSON only. {\"title\": \"\", \"description\": \"\", \"scenes\": [{\"text\": \"\", \"visual_query\": \"\"}]}"
    )
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())
    
    v_clips = []
    a_clips = []
    
    for i, scene in enumerate(data['scenes']):
        print(f"🎬 Scene {i+1}...")
        a_path = make_audio(scene['text'], i)
        a_clip = AudioFileClip(a_path)
        a_clips.append(a_clip)

        img_res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic 8k, dark science mystery, 9:16: {scene['visual_query']}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: f.write(img_res.generated_images[0].image.image_bytes)
        
        clip = ImageClip(img_path).set_duration(a_clip.duration).resize(height=1920)
        v_clips.append(apply_ken_burns(clip, a_clip.duration))

    voice_final = concatenate_audioclips(a_clips)
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.12).set_duration(voice_final.duration)
        final_audio = CompositeAudioClip([bg, voice_final])
    else: final_audio = voice_final

    video = concatenate_videoclips(v_clips, method="compose").set_audio(final_audio)
    video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    print("📤 Uploading...")
    youtube.videos().insert(
        part="snippet,status",
        body={"snippet": {"title": data['title'] + " #Shorts", "description": data['description'], "categoryId": "27"}, 
              "status": {"privacyStatus": "public"}},
        media_body=MediaFileUpload("final_short.mp4", chunksize=-1, resumable=True)
    ).execute()
    print("✅ Complete!")

if __name__ == "__main__":
    produce_short()
