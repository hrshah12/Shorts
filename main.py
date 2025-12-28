import os, requests, random, json, math, numpy
import PIL.Image, io
from moviepy.editor import VideoFileClip, AudioFileClip, CompositeVideoClip, concatenate_videoclips, ImageClip, CompositeAudioClip
import moviepy.video.fx.all as vfx
from google import genai
from google.genai import types

# --- CLIENT SETUP ---
client = genai.Client(api_key=os.getenv("GEMINI_KEY"))

def generate_visual_with_gemini(prompt_text, index):
    """Uses Gemini 2.5 Flash Image to generate high-fidelity 9:16 visuals."""
    print(f"🎨 Generating Cinema Visual {index}: {prompt_text}")
    response = client.models.generate_content(
        model="gemini-2.5-flash-image",
        contents=[f"Cinematic 4K documentary style, ultra-detailed, 9:16 aspect ratio: {prompt_text}"],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio="9:16")
        )
    )
    for part in response.parts:
        if part.inline_data:
            img = PIL.Image.open(io.BytesIO(part.inline_data.data))
            path = f"ai_v_{index}.png"
            img.save(path)
            return path
    return None

def create_ultimate_studio_short():
    # 1. Script Generation (Using the high-stakes MrBeast logic from before)
    data = generate_mrbeast_script() 
    
    # 2. Audio & Ducking Setup
    voice = AudioFileClip("voice.mp3") # Your narration
    # Load a background track (Ensure you have 'background.mp3' in your folder)
    bg_music = AudioFileClip("background.mp3").volumex(0.1).set_duration(voice.duration)
    final_audio = CompositeAudioClip([voice, bg_music])

    clip_dur = (voice.duration / len(data['scenes'])) + 0.5 
    final_clips = []

    for i, scene in enumerate(data['scenes']):
        # Try Pexels first, fallback to Gemini Image Generation
        try:
            vid_url = fetch_pexels_video(scene['visual_query'])
            clip = VideoFileClip(vid_url).resize(height=1920).crop(x_center=540, width=1080)
        except:
            img_path = generate_visual_with_gemini(scene['text'], i)
            clip = ImageClip(img_path).set_duration(clip_dur).resize(height=1920)
        
        # Apply Ken Burns + Color Grade + Fade
        clip = clip.set_duration(clip_dur).crossfadein(0.5)
        clip = apply_ken_burns(clip, clip_dur)
        final_clips.append(clip)

    # 3. Concatenate with 'compose' method to eliminate jitter
    final_v = concatenate_videoclips(final_clips, method="compose", padding=-0.5)
    final_v = final_v.set_audio(final_audio).set_duration(voice.duration)
    
    final_v.write_videofile("studio_output.mp4", fps=24, codec="libx264", audio_codec="aac")

if __name__ == "__main__":
    create_ultimate_studio_short()
