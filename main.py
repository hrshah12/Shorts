import os
import requests
from elevenlabs.client import ElevenLabs
from moviepy.editor import VideoFileClip, AudioFileClip, TextClip, CompositeVideoClip
from google import genai

# 1. Setup API Keys
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")

# Initialize Clients
client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

def generate_science_fact():
    response = client_gemini.models.generate_content(
        model="gemini-2.5-flash", 
        contents="Give me one mind-blowing science fact that is under 20 words. No intro, just the fact."
    )
    return response.text

def get_pexels_video(query):
    url = f"https://api.pexels.com/videos/search?query={query}&per_page=1&orientation=portrait"
    headers = {"Authorization": PEXELS_KEY}
    r = requests.get(url, headers=headers).json()
    video_url = r['videos'][0]['video_files'][0]['link']
    with open("background.mp4", 'wb') as f:
        f.write(requests.get(video_url).content)
    return "background.mp4"

def create_short():
    fact_text = generate_science_fact()
    print(f"Fact: {fact_text}")
    
    # Generate Audio - UPDATED FOR 2025 SDK
    audio_generator = client_eleven.text_to_speech.convert(
        text=fact_text,
        voice_id="cgSgspJ2msm6clMCkdW9", # This is the ID for 'Bella'
        model_id="eleven_multilingual_v2",
        output_format="mp3_44100_128"
    )
    
    # Save audio chunks to a file
    with open("voice.mp3", "wb") as f:
        for chunk in audio_generator:
            if chunk:
                f.write(chunk)
    
    video_path = get_pexels_video("galaxy")
    video_clip = VideoFileClip(video_path).subclip(0, 5)
    audio_clip = AudioFileClip("voice.mp3")
    video_clip = video_clip.set_duration(audio_clip.duration)
    
    txt_clip = TextClip(fact_text, fontsize=70, color='white', method='caption', size=(video_clip.w*0.8, None))
    txt_clip = txt_clip.set_position('center').set_duration(audio_clip.duration)
    
    final_video = CompositeVideoClip([video_clip, txt_clip])
    final_video.set_audio(audio_clip)
    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264")

if __name__ == "__main__":
    create_short()




