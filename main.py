import os, json, base64, re, pickle, math, numpy, PIL.Image, io
from google import genai
from google.genai import types
from google.cloud import texttospeech
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from moviepy.editor import ImageClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips, CompositeAudioClip

# --- 1. CONFIG & CLIENTS ---
GEMINI_KEY = os.getenv("GEMINI_KEY")
client = genai.Client(api_key=GEMINI_KEY)
tts_client = texttospeech.TextToSpeechClient(client_options={"api_key": GEMINI_KEY})

# --- 2. CINEMATIC EFFECTS (KEN BURNS) ---
def apply_ken_burns(clip, duration):
    """Creates a smooth zoom-in effect for still images."""
    def effect(get_frame, t):
        img = PIL.Image.fromarray(get_frame(t))
        # Zoom from 100% to 115% over the duration of the clip
        zoom = 1 + (0.15 * (t / duration))
        new_size = [math.ceil(img.size[0] * zoom), math.ceil(img.size[1] * zoom)]
        img = img.resize(new_size, PIL.Image.LANCZOS)
        # Center crop back to 1080x1920
        x = (new_size[0] - 1080) / 2
        y = (new_size[1] - 1920) / 2
        img = img.crop([x, y, x + 1080, y + 1920])
        return numpy.array(img)
    return clip.fl(effect)

# --- 3. STUDIO VOICE GENERATION ---
def make_audio(text, i):
    input_text = texttospeech.SynthesisInput(text=text)
    voice = texttospeech.VoiceSelectionParams(language_code="en-US", name="en-US-Studio-O")
    audio_config = texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3, speaking_rate=0.9, pitch=-1.5)
    response = tts_client.synthesize_speech(input=input_text, voice=voice, audio_config=audio_config)
    path = f"audio_{i}.mp3"
    with open(path, "wb") as out: out.write(response.audio_content)
    return path

# --- 4. THE PRODUCTION PIPELINE ---
def produce_short():
    print("🤖 Generating High-Stakes Science Script...")
    prompt = (
        "Act as a Documentary Director. Write a 55s script about a mind-bending science mystery. "
        "1. THE HOOK: Start with a terrifying or unexplained fact. "
        "2. THE LOOP: The very last sentence must end so that it connects perfectly back to the first sentence. "
        "3. FORMAT: Return ONLY JSON: "
        '{"title": "UPPERCASE TITLE", "description": "str", "scenes": [{"text": "str", "visual_query": "hyper-realistic 8k prompt"}]}'
    )
    res = client.models.generate_content(model="gemini-2.0-flash", contents=prompt)
    data = json.loads(re.search(r'\{.*\}', res.text, re.DOTALL).group())
    
    v_clips, a_clips = [], []
    for i, scene in enumerate(data['scenes']):
        # Audio
        a_path = make_audio(scene['text'], i)
        a_clip = AudioFileClip(a_path)
        a_clips.append(a_clip)

        # Visuals
        img_res = client.models.generate_images(
            model='imagen-3.0-generate-002',
            prompt=f"Cinematic 8k, documentary photography, 9:16: {scene['visual_query']}",
            config=types.GenerateImagesConfig(aspect_ratio="9:16")
        )
        img_path = f"img_{i}.png"
        with open(img_path, "wb") as f: f.write(img_res.generated_images[0].image.image_bytes)
        
        # Apply Ken Burns for cinematic movement
        clip = ImageClip(img_path).set_duration(a_clip.duration).resize(height=1920)
        clip = apply_ken_burns(clip, a_clip.duration)
        v_clips.append(clip)

    # Audio Mixing with Ducking
    voice_final = concatenate_audioclips(a_clips)
    if os.path.exists("background.mp3"):
        bg = AudioFileClip("background.mp3").volumex(0.12).set_duration(voice_final.duration)
        final_audio = CompositeAudioClip([bg, voice_final])
    else:
        final_audio = voice_final

    # Final Render
    print("🎞️ Rendering Cinematic Short...")
    video = concatenate_videoclips(v_clips, method="compose").set_audio(final_audio)
    video.write_videofile("final_short.mp4", fps=24, codec="libx264", audio_codec="aac")
    print("✅ Done!")

if __name__ == "__main__":
    produce_short()
