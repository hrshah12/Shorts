import os, json, time, random, numpy as np
from google import genai
from google.genai import types
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials
from elevenlabs.client import ElevenLabs
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, TextClip, CompositeVideoClip, CompositeAudioClip
import PIL.Image

# --- 1. SETUP ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
TOKEN_JSON = os.getenv("TOKEN_JSON")

client_google = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

# --- 2. THE CAPTION ENGINE (High Retention) ---
def create_dynamic_captions(text, duration, video_size=(1080, 1920)):
    """Creates word-by-word captions that pop in the center."""
    words = text.split()
    word_duration = duration / len(words)
    caption_clips = []
    
    for i, word in enumerate(words):
        # Professional Styling: Bold Yellow or White text with black stroke
        txt_clip = TextClip(
            word.upper(),
            fontsize=120,
            color='yellow' if i % 2 == 0 else 'white',
            font='Arial-Bold',
            stroke_color='black',
            stroke_width=3,
            method='caption',
            size=(video_size[0]*0.8, None)
        ).set_start(i * word_duration).set_duration(word_duration).set_position('center')
        
        caption_clips.append(txt_clip)
    return caption_clips

# --- 3. THE PRODUCTION PIPELINE ---
def produce_viral_short():
    # A. Script & Topic
    topic = "The hidden gateway in the Amazon Rainforest"
    data = get_viral_content(topic) # Uses fallback logic from prev version

    # B. Voiceover
    full_text = " ".join([s['text'] for s in data['scenes']])
    voice_gen = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in voice_gen: f.write(chunk)
    
    narration = AudioFileClip("voice.mp3")
    
    # C. Background Music (Auto-Ducking)
    # Ensure you have a 'mystery_bg.mp3' in your repo
    if os.path.exists("mystery_bg.mp3"):
        bg_music = AudioFileClip("mystery_bg.mp3").volumex(0.1).set_duration(narration.duration)
        final_audio = CompositeAudioClip([narration, bg_music])
    else:
        final_audio = narration

    # D. Visuals & Dynamic Captions
    scene_dur = narration.duration / len(data['scenes'])
    final_clips = []

    for i, scene in enumerate(data['scenes']):
        img_path = get_visual(scene['visual_query'], i)
        if img_path:
            # Base Image with Ken Burns Zoom
            base = ImageClip(img_path).set_duration(scene_dur).resize(height=1920)
            
            # Layering Captions on top of the Image
            captions = create_dynamic_captions(scene['text'], scene_dur)
            scene_composite = CompositeVideoClip([base] + captions)
            final_clips.append(scene_composite)

    # E. Final Render & Upload
    final_video = concatenate_videoclips(final_clips, method="compose").set_audio(final_audio)
    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    
    upload_to_youtube("final_short.mp4", data)

if __name__ == "__main__":
    produce_viral_short()
