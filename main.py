import os
import json
import base64
import random
import asyncio
import glob
import re
import time
import numpy as np
from PIL import Image
from moviepy.editor import *
from moviepy.video.fx.all import resize, crop
import google.generativeai as genai
from google.cloud import texttospeech
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from series_manager import SeriesManager
from analytics import Analytics
from dotenv import load_dotenv

# For Imagen 3 via Vertex AI
try:
    import vertexai
    from vertexai.vision_models import ImageGenerationModel
except ImportError:
    vertexai = None
    ImageGenerationModel = None

load_dotenv()

# --- CONFIG ---
W, H = 1080, 1920
# Look for any possible name the user might have used for the Gemini API Key
GEMINI_API_KEY = os.getenv("GEMINI_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
TOKEN_JSON_STR = os.getenv("TOKEN_JSON") or os.getenv("YT_TOKEN_BASE64")
PROJECT_ID = os.getenv("GOOGLE_CLOUD_PROJECT", "calcium-storm-387317")
LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")

# Handle Service Account for GitHub Actions / Serverless
GCP_SA_JSON = os.getenv("GCP_SA_JSON")
if GCP_SA_JSON:
    try:
        sa_path = os.path.join(os.getcwd(), "gcp_sa.json")
        with open(sa_path, "w") as f:
            f.write(GCP_SA_JSON)
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = sa_path
        print("✅ Service Account configured.")
    except Exception as e:
        print(f"Warning: Failed to write Service Account JSON: {e}")
else:
    print("📢 NOTE: GCP_SA_JSON secret not found. Google Cloud TTS and Imagen 3 (Vertex AI) require a Service Account to run in GitHub Actions.")

# Configure Gemini
if GEMINI_API_KEY:
    try:
        genai.configure(api_key=GEMINI_API_KEY)
        print("✅ Gemini API Key configured.")
    except Exception as e:
        print(f"❌ Gemini configuration failed: {e}")
else:
    print("❌ ERROR: No Gemini API Key found (check GEMINI_KEY or GEMINI_API_KEY secrets).")

# Initialize Vertex AI for Imagen
imagen_model = None
if vertexai and PROJECT_ID:
    try:
        vertexai.init(project=PROJECT_ID, location=LOCATION)
        imagen_model = ImageGenerationModel.from_pretrained("imagen-3.0-generate-001")
        print("✅ Vertex AI (Imagen) initialized.")
    except Exception as e:
        print(f"⚠️ Warning: Vertex AI initialization failed (likely missing Service Account or Billing): {e}")

# Initialize TTS Client
tts_client = None
try:
    tts_client = texttospeech.TextToSpeechClient()
    print("✅ Text-to-Speech client initialized.")
except Exception as e:
    print(f"⚠️ Warning: TTS client initialization failed (likely missing Service Account): {e}")

sm = SeriesManager()
analytics = Analytics()

def get_gemini_response(prompt, json_mode=True):
    model = genai.GenerativeModel('gemini-1.5-pro')
    # If no API key was configured, this will raise a clear error
    response = model.generate_content(prompt, generation_config={"response_mime_type": "application/json"} if json_mode else None)
    if json_mode:
        try:
            return json.loads(response.text)
        except:
            match = re.search(r"\{.*\}", response.text, re.DOTALL)
            if match:
                return json.loads(match.group())
    return response.text

async def generate_topic():
    prompt = """
    Generate a trending, cinematic educational topic for a 60-second YouTube Short.
    The topic should be mind-blowing, scientific, or historical.
    Return JSON format: {"topic": "string", "category": "string", "mood": "dark|mysterious|energetic|calm"}
    """
    res = get_gemini_response(prompt)
    while sm.is_used(res['topic']):
        res = get_gemini_response(prompt)
    return res

async def generate_script(topic_info):
    prompt = f"""
    Create a 10-scene script for a 58-second YouTube Short about: {topic_info['topic']}.
    Category: {topic_info['category']}. Mood: {topic_info['mood']}.
    Each scene should be approx 5.8 seconds long.
    For each scene, provide:
    1. 'narration': A captivating narration sentence.
    2. 'image_prompt': A detailed prompt for Imagen 3 to generate a cinematic, high-quality 9:16 image.
    3. 'emphasis': Boolean, true if this scene should have a 'boom' sound effect.

    Return a list of 10 scenes in JSON format: {"title": "...", "scenes": [{"narration": "...", "image_prompt": "...", "emphasis": bool}, ...]}
    """
    return get_gemini_response(prompt)

def generate_image(prompt, filename):
    print(f"🎨 Generating image: {filename}")
    if not imagen_model:
        print("   -> Fallback: Creating placeholder image.")
        img = Image.new('RGB', (W, H), color=(random.randint(10,40), random.randint(10,40), random.randint(10,40)))
        img.save(filename)
        return

    try:
        images = imagen_model.generate_images(
            prompt=prompt,
            number_of_images=1,
            aspect_ratio="9:16",
            safety_filter_level="block_some",
            person_generation="allow_adult"
        )
        images[0].save(location=filename, include_generation_parameters=False)
    except Exception as e:
        print(f"   ❌ IMAGE GENERATION ERROR: {e}")
        # Detailed alerts for common issues
        if "billing" in str(e).lower():
            print("   🚨 ALERT: Billing issue detected for Imagen 3.")
        elif "quota" in str(e).lower():
            print("   🚨 ALERT: Quota exceeded for Imagen 3.")

        img = Image.new('RGB', (W, H), color=(30, 30, 30))
        img.save(filename)

def generate_tts(text, filename):
    print(f"🎙️ Generating voice: {filename}")
    if not tts_client:
        print("   -> Fallback: TTS not available (skipping audio).")
        return

    try:
        synthesis_input = texttospeech.SynthesisInput(text=text)
        voice = texttospeech.VoiceSelectionParams(
            language_code="en-US",
            name="en-US-Neural2-J",
            ssml_gender=texttospeech.SsmlVoiceGender.MALE
        )
        audio_config = texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3)
        response = tts_client.synthesize_speech(input=synthesis_input, voice=voice, audio_config=audio_config)
        with open(filename, "wb") as out:
            out.write(response.audio_content)
    except Exception as e:
        print(f"   ❌ TTS ERROR: {e}")

def apply_ken_burns(clip, duration, zoom_ratio=1.1):
    return clip.resize(lambda t: 1 + (zoom_ratio - 1) * (t / duration)).set_position('center')

async def create_video(script, topic_info):
    episode = sm.get_episode()
    title = script.get('title', topic_info['topic'])
    print(f"🎬 Creating Episode {episode}: {title}")

    scene_clips = []

    music_map = {
        "dark": "dark_drone.mp3",
        "mysterious": "assests/mystery_bg.mp3",
        "energetic": "glitch.mp3",
        "calm": "background.mp3"
    }
    bg_music_file = music_map.get(topic_info['mood'], "background.mp3")
    if not os.path.exists(bg_music_file):
        bg_music_file = "background.mp3"

    for i, scene in enumerate(script['scenes']):
        img_file = f"scene_{i}.png"
        aud_file = f"scene_{i}.mp3"

        generate_image(scene['image_prompt'], img_file)
        generate_tts(scene['narration'], aud_file)

        if not os.path.exists(aud_file):
            duration = 5.8
            audio = None
        else:
            audio = AudioFileClip(aud_file)
            duration = audio.duration

        img_clip = ImageClip(img_file).set_duration(duration)
        img_clip = img_clip.fx(resize, width=W)
        if img_clip.h < H:
            img_clip = img_clip.fx(resize, height=H)
        img_clip = img_clip.fx(crop, x_center=img_clip.w/2, y_center=img_clip.h/2, width=W, height=H)

        img_clip = apply_ken_burns(img_clip, duration)

        txt = TextClip(
            scene['narration'].upper(),
            fontsize=65,
            color='white',
            font='DejaVu-Sans',
            method='caption',
            size=(W*0.8, None),
            stroke_color='black',
            stroke_width=2
        ).set_duration(duration).set_position(('center', H*0.75))

        video_scene = CompositeVideoClip([img_clip, txt])

        scene_audio_elements = []
        if audio:
            scene_audio_elements.append(audio)

        if scene.get('emphasis') and os.path.exists("assests/boom.mp3"):
            boom = AudioFileClip("assests/boom.mp3").volumex(0.5)
            scene_audio_elements.append(boom.set_start(0))

        if i > 0 and os.path.exists("assests/whoosh.mp3"):
            whoosh = AudioFileClip("assests/whoosh.mp3").volumex(0.3)
            scene_audio_elements.append(whoosh.set_start(0))

        if scene_audio_elements:
            video_scene = video_scene.set_audio(CompositeAudioClip(scene_audio_elements))

        scene_clips.append(video_scene)

    final_video = concatenate_videoclips(scene_clips, method="compose")

    if os.path.exists(bg_music_file):
        bg_music = AudioFileClip(bg_music_file).volumex(0.12).loop(duration=final_video.duration)
        if final_video.audio:
            final_audio = CompositeAudioClip([final_video.audio, bg_music])
        else:
            final_audio = bg_music
        final_video = final_video.set_audio(final_audio)

    output_file = "final_short.mp4"
    final_video.write_videofile(output_file, fps=24, codec="libx264", audio_codec="aac")
    return output_file, title

def upload_to_youtube(video_file, title, description):
    print(f"🚀 Uploading to YouTube: {title}")
    if not TOKEN_JSON_STR:
        print("❌ Error: TOKEN_JSON or YT_TOKEN_BASE64 secret not found.")
        return None

    try:
        raw_token = json.loads(base64.b64decode(TOKEN_JSON_STR.strip().strip("'").strip('"')))
        yt = build("youtube", "v3", credentials=Credentials.from_authorized_user_info(raw_token))

        body = {
            "snippet": {
                "title": title[:100],
                "description": description,
                "categoryId": "27",
                "tags": ["shorts", "educational", "science", "history"]
            },
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        }

        insert_request = yt.videos().insert(
            part="snippet,status",
            body=body,
            media_body=MediaFileUpload(video_file, chunksize=-1, resumable=True)
        )

        response = insert_request.execute()
        return response.get('id')
    except Exception as e:
        print(f"❌ YOUTUBE UPLOAD ERROR: {e}")
        return None

async def main():
    try:
        print("🤖 Generating Topic...")
        topic_info = await generate_topic()
        print(f"🌟 Topic: {topic_info['topic']}")

        print("📝 Generating Script...")
        script = await generate_script(topic_info)

        print("🎬 Rendering Video...")
        video_file, title = await create_video(script, topic_info)

        desc = f"{title}\n\n#shorts #educational #cinematic #{topic_info['category'].replace(' ', '')}"
        video_id = upload_to_youtube(video_file, title, desc)

        if video_id:
            print(f"✅ SUCCESS! Video ID: {video_id}")
            sm.mark_used(topic_info['topic'])
            analytics.log_video(topic_info['topic'], topic_info['category'], "Success", video_id)
        else:
            print("❌ Video generation completed but upload failed.")
            analytics.log_video(topic_info['topic'], topic_info['category'], "Failed - Upload Error")

    except Exception as e:
        print(f"💥 CRITICAL ERROR: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Cleanup
        print("🧹 Cleaning up...")
        for f in glob.glob("scene_*") + ["final_short.mp4"]:
            if os.path.exists(f):
                try: os.remove(f)
                except: pass

if __name__ == "__main__":
    asyncio.run(main())
