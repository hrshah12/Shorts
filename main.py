import os, json, time, random, base64, wave, re
from google import genai
from google.genai import types, errors
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, TextClip, CompositeVideoClip, ColorClip, concatenate_audioclips

# --- CONFIG ---
GCP_JSON_BASE64 = os.getenv("GCP_SA_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")
GCP_PROJECT_ID = "your-project-id" # UPDATE THIS
LOCATION = "us-central1"

# Auth Setup
decoded_key = base64.b64decode(GCP_JSON_BASE64).decode("utf-8")
creds = service_account.Credentials.from_service_account_info(json.loads(decoded_key))
client = genai.Client(vertexai=True, project=GCP_PROJECT_ID, location=LOCATION, credentials=creds)

def get_dynamic_script(topic):
    """Generates a script with tone markers like [SPOOKY] or [INTENSE]."""
    prompt = f"""
    Write a 50s mystery script about {topic}. 
    Each scene text MUST start with a tone marker: [SPOOKY], [MYSTERIOUS], or [STORYTELLER].
    Return ONLY JSON: {{
        "title": "", "description": "", "tags": [],
        "scenes": [{"text": "[TONE] text...", "visual_query": "prompt for imagen"}]
    }}
    """
    response = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    return json.loads(response.text.strip().replace("```json", "").replace("```", ""))

def generate_styled_audio(text, index):
    """Parses tone markers and generates styled audio."""
    tone_match = re.search(r"\[(.*?)\]", text)
    tone = tone_match.group(1).lower() if tone_match else "mysterious"
    clean_text = re.sub(r"\[.*?\]", "", text).strip()
    
    style_map = {
        "spooky": "Say this in a chilling, quiet, breathy horror whisper:",
        "mysterious": "Say this in a deep, cinematic, curious narrator voice:",
        "storyteller": "Say this in an engaging, warm but suspenseful storytelling tone:"
    }
    style_prompt = style_map.get(tone, style_map["mysterious"])
    
    response = client.models.generate_content(
        model="gemini-2.5-flash-tts",
        contents=f"{style_prompt} {clean_text}",
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede")
                )
            )
        )
    )
    
    filename = f"audio_{index}.wav"
    audio_data = response.candidates[0].content.parts[0].inline_data.data
    with wave.open(filename, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(24000)
        wf.writeframes(audio_data)
    return filename

def produce_video():
    data = get_dynamic_script("The Whispering Woods of Hoia Baciu")
    audio_clips = []
    video_clips = []
    
    for i, scene in enumerate(data['scenes']):
        # Generate Styled Audio
        a_path = generate_styled_audio(scene['text'], i)
        a_clip = AudioFileClip(a_path)
        audio_clips.append(a_clip)
        
        # Generate Visual
        img_resp = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=scene['visual_query'],
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: f.write(img_resp.generated_images[0].image.image_bytes)
        
        v_clip = ImageClip(img_path).set_duration(a_clip.duration).resize(height=1920)
        video_clips.append(v_clip)

    final_audio = concatenate_audioclips(audio_clips)
    final_video = concatenate_videoclips(video_clips, method="compose").set_audio(final_audio)
    final_video.write_videofile("output.mp4", fps=24)

if __name__ == "__main__":
    produce_video()
