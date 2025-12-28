import os, requests, random, json
import PIL.Image
import math
import numpy

# Fix for MoviePy ANTIALIAS error
if not hasattr(PIL.Image, 'ANTIALIAS'):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS

from elevenlabs.client import ElevenLabs
from moviepy.editor import VideoFileClip, AudioFileClip, TextClip, CompositeVideoClip, concatenate_videoclips
from google import genai

# Setup
GEMINI_KEY = os.getenv("GEMINI_KEY")
ELEVEN_KEY = os.getenv("ELEVEN_KEY")
PEXELS_KEY = os.getenv("PEXELS_KEY")

client_gemini = genai.Client(api_key=GEMINI_KEY)
client_eleven = ElevenLabs(api_key=ELEVEN_KEY)

def generate_viral_script():
    # Viral Niches with high "Curiosity Gaps"
    niches = [
        "the terrifying scale of the largest stars",
        "why your brain creates false memories",
        "the engineering secret of the Pyramids",
        "how the immune system fights cellular horror",
        "the physics of why time slows down in space"
    ]
    topic = random.choice(niches)
    
    prompt = f"""
    Create a 55-second viral documentary script about {topic}. 
    STRICT RULES:
    1. START with a shocking 'Negative Hook' (e.g., 'You've been lied to about...').
    2. END with a sentence that perfectly loops back to the first word of the script.
    3. FORMAT as JSON: 
       {{ "title": "Viral Title", "description": "SEO Desc", 
         "scenes": [ {{"text": "1 short sentence", "visual_query": "specific keyword"}}, ... ] }}
    4. Provide EXACTLY 12 SCENES for fast-paced cutting.
    """
    response = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    return json.loads(response.text.replace("```json", "").replace("```", "").strip())

def zoom_in_effect(clip, zoom_ratio=0.04):
    """Smooth Ken Burns zoom-in effect compatible with MoviePy v1.0.3."""
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        base_size = img.size
        # Calculate new size based on time 't'
        new_size = [
            math.ceil(img.size[0] * (1 + (zoom_ratio * t))),
            math.ceil(img.size[1] * (1 + (zoom_ratio * t)))
        ]
        # Resize and center-crop to maintain original aspect ratio
        img = img.resize(new_size, PIL.Image.LANCZOS)
        x = (new_size[0] - base_size[0]) / 2
        y = (new_size[1] - base_size[1]) / 2
        img = img.crop([x, y, new_size[0] - x, new_size[1] - y])
        return numpy.array(img.resize(base_size, PIL.Image.LANCZOS))
        
    # We use .fl() instead of .transform()
    return clip.fl(effect)

def create_viral_short():
    data = generate_viral_script()
    print(f"🚀 Viral Hook: {data['scenes'][0]['text']}")
    
    with open("metadata.json", "w") as f:
        json.dump({"title": data['title'], "description": data['description']}, f)

    # Audio Generation using the fast Turbo model
    full_text = " ".join([s['text'] for s in data['scenes']])
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_turbo_v2_5"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice_audio = AudioFileClip("voice.mp3")
    duration_per_clip = voice_audio.duration / 12

    final_clips = []
    for i, scene in enumerate(data['scenes']):
        # Fetch video
        url = f"https://api.pexels.com/videos/search?query={scene['visual_query']}&per_page=1&orientation=portrait"
        headers = {"Authorization": PEXELS_KEY}
        r = requests.get(url, headers=headers).json()
        vid_url = r['videos'][0]['video_files'][0]['link']
        
        with open(f"s_{i}.mp4", 'wb') as f: f.write(requests.get(vid_url).content)
        
        clip = VideoFileClip(f"s_{i}.mp4").resize(height=1920)
        clip = clip.crop(x_center=clip.w/2, y_center=960, width=1080, height=1920).set_duration(duration_per_clip)
        
        # Apply Zoom & Captions
        clip = zoom_in_effect(clip)
        txt = TextClip(scene['text'].upper(), fontsize=70, color='yellow', font='Arial-Bold',
                       method='caption', size=(800, None), stroke_color='black', stroke_width=3)
        txt = txt.set_duration(duration_per_clip).set_position(('center', 'center')) # CENTER PUNCH
        
        final_clips.append(CompositeVideoClip([clip, txt]))

    final_v = concatenate_videoclips(final_clips)
    final_v.audio = voice_audio
    final_v.write_videofile("final_short.mp4", fps=24, codec="libx264")

if __name__ == "__main__":
    create_viral_short()

