import os
import requests
import google.generativeai as genai
from elevenlabs import generate, save, set_api_key
from moviepy.editor import VideoFileClip, AudioFileClip, TextClip, CompositeVideoClip

# 1. Setup API Keys (These come from your GitHub Secrets)
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")

genai.configure(api_key=GEMINI_KEY)
set_api_key(ELEVEN_KEY)

def generate_science_fact():
    """Ask Gemini for an interesting science fact."""
    model = genai.GenerativeModel('gemini-pro')
    prompt = "Give me one mind-blowing science fact that is under 20 words. No intro, just the fact."
    response = model.generate_content(prompt)
    return response.text

def get_pexels_video(query):
    """Fetch a vertical nature/science video from Pexels."""
    url = f"https://api.pexels.com/videos/search?query={query}&per_page=1&orientation=portrait"
    headers = {"Authorization": PEXELS_KEY}
    r = requests.get(url, headers=headers).json()
    video_url = r['videos'][0]['video_files'][0]['link']
    
    with open("background.mp4", 'wb') as f:
        f.write(requests.get(video_url).content)
    return "background.mp4"

def create_short():
    # Step A: Get Content
    fact_text = generate_science_fact()
    print(f"Fact: {fact_text}")
    
    # Step B: Generate Audio
    audio_data = generate(text=fact_text, voice="Bella", model="eleven_monolingual_v1")
    save(audio_data, "voice.mp3")
    
    # Step C: Get Video
    video_path = get_pexels_video("galaxy")
    
    # Step D: Edit Video with MoviePy
    video_clip = VideoFileClip(video_path).subclip(0, 5) # Take 5 seconds
    audio_clip = AudioFileClip("voice.mp3")
    
    # Ensure video matches audio length
    video_clip = video_clip.set_duration(audio_clip.duration)
    
    # Add Text Overlay
    txt_clip = TextClip(fact_text, fontsize=70, color='white', method='caption', size=(video_clip.w*0.8, None))
    txt_clip = txt_clip.set_position('center').set_duration(audio_clip.duration)
    
    # Combine everything
    final_video = CompositeVideoClip([video_clip, txt_clip])
    final_video.set_audio(audio_clip)
    
    # Export
    final_video.write_videofile("final_short.mp4", fps=24, codec="libx264")

if __name__ == "__main__":
    create_short()