import os, requests, random, json
import PIL.Image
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

# 1. Automatic Niche Shuffling
NICHES = [
    "the complex cellular mechanics of the human body",
    "how different species adapted unique survival functions",
    "the physics of how galaxies are formed in deep space",
    "the engineering behind the world's most complex megastructures",
    "how the human brain processes consciousness"
]

def generate_pro_content():
    topic = random.choice(NICHES)
    prompt = f"""
    Act as a documentary director. Create a 50-second script about {topic}.
    Return a JSON object with:
    'title': A viral, curiosity-inducing YouTube Short title.
    'description': A 2-sentence SEO description with hashtags.
    'scenes': A list of 6 scenes, each with 'text' (narration) and 'visual_query' (2-word Pexels search).
    """
    response = client_gemini.models.generate_content(model="gemini-2.5-flash", contents=prompt)
    clean_json = response.text.replace("```json", "").replace("```", "").strip()
    return json.loads(clean_json)

def get_vertical_video(query, index):
    # Requesting HD portrait videos from Pexels
    url = f"https://api.pexels.com/videos/search?query={query}&per_page=1&orientation=portrait"
    headers = {"Authorization": PEXELS_KEY}
    r = requests.get(url, headers=headers).json()
    video_data = r['videos'][0]['video_files'][0]
    
    video_url = video_data['link']
    filename = f"scene_{index}.mp4"
    with open(filename, 'wb') as f:
        f.write(requests.get(video_url).content)
    return filename

def create_pro_short():
    data = generate_pro_content()
    print(f"🎬 Creating: {data['title']}")
    
    # Save Metadata for the upload script
    with open("metadata.json", "w") as f:
        json.dump({"title": data['title'], "description": data['description']}, f)

    final_clips = []
    full_text = " ".join([s['text'] for s in data['scenes']])
    
    # Audio Generation
    audio_gen = client_eleven.text_to_speech.convert(
        text=full_text, voice_id="cgSgspJ2msm6clMCkdW9", model_id="eleven_multilingual_v2"
    )
    with open("voice.mp3", "wb") as f:
        for chunk in audio_gen: f.write(chunk)
    
    voice_audio = AudioFileClip("voice.mp3")
    duration_per_scene = voice_audio.duration / len(data['scenes'])

    # Scene Processing
    for i, scene in enumerate(data['scenes']):
        raw_vid = get_vertical_video(scene['visual_query'], i)
        clip = VideoFileClip(raw_vid)
        
        # EXACT 9:16 VERTICAL CROP (1080x1920)
        # We resize based on height, then crop the sides to keep it centered
        target_ratio = 9/16
        clip = clip.resize(height=1920)
        clip = clip.crop(x_center=clip.w/2, y_center=960, width=1080, height=1920)
        clip = clip.set_duration(duration_per_scene)
        
        # SUBTLE CAPTIONS: No background box, just a slight shadow
        txt = TextClip(scene['text'], fontsize=40, color='white', font='Arial-Bold',
                       method='caption', size=(850, None), stroke_color='black', stroke_width=1)
        txt = txt.set_duration(duration_per_scene).set_position(('center', 1500))
        
        final_clips.append(CompositeVideoClip([clip, txt]))

    final_v = concatenate_videoclips(final_clips)
    final_v.audio = voice_audio
    final_v.write_videofile("final_short.mp4", fps=24, codec="libx264")

if __name__ == "__main__":
    create_pro_short()



