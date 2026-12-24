"""Timed H3 instructions shared by producer and customer. Transcriptions aren't creative prompts."""
from reference_lipsync import validate_scene

SETTINGS = {
    'original': 'Keep the same setting, background, color palette and lighting as in the photo. Let only existing details move gently.',
    'rain': 'Beside a rain-streaked window overlooking a river at night, distant amber city lights out of focus, soft warm key from the left. Tiny droplets travel down the glass on the right.',
    'studio': 'In a portrait studio with a warm taupe cyclorama, large softbox out of frame on the left, amber rim light, delicate falloff to shadow.',
    'office': 'In an elegant high-rise office at blue hour, walnut paneling to the left, distant skyline through floor-to-ceiling glass to the right, soft daylight on the face.',
    'garden': 'In a quiet tea room with pale oak beams, a sunlit courtyard beyond, a gentle breeze in distant bamboo and diffused light on the face.',
    'coast': 'On a coastal terrace at sunset, a soft peach horizon above a gently rolling sea, warm rim light and soft frontal fill. A small breeze brushes the tips of the hair.'
}


def timed_payload(photo_id, voice_id, duration, scene, cues, spoken):
    location = SETTINGS[validate_scene(scene)]
    identity = ('fully_preserved - preserve the entire setting and the person.' if scene == 'original' else
                'Use only the person as the identity and wardrobe reference. Replace the entire background with the specified location and match the light on the person to it.')
    # Time boundaries are useful even when names or words have been transcribed incorrectly.
    spans = []
    for cue in cues or ():
        start, end = max(0, float(cue['start'])), min(duration, float(cue['end']))
        if start < end:
            spans.append(f'{start:.2f}–{end:.2f}s')
    acting = 'S1 listens with relaxed closed lips for the entire shot. No speaking.'
    if spoken or spans:
        acting = ('S1 speaks in the exact voice, language, phrasing and pace heard in Audio 1, reacting to the meaning with subtle eye and eyebrow movements. '
                  'Match each syllable and pause. Return the lips to rest between phrases. Never mouth the music or any background vocals.')
        if spans:
            acting += ' Approximate speaking windows are ' + ', '.join(spans[:32]) + '. Follow the sound if timing differs.'
    body = f"""subject_definitions:
<Subject 1> (S1) is the single person from <Picture 1>. Preserve identity, age, facial proportions, hairline, skin marks, teeth and clothing.
<Audio 1> is the timed performance. Only the foreground speaker is on camera.

summary:
One continuous {duration}-second cinematic, photorealistic 9:16 portrait of S1. {location}

retention_analysis:
<Picture 1>: {identity}
<Audio 1>: fully_copy - keep the original sound and timing throughout. Synchronize the lips precisely with the foreground voice.

detailed_description:
[Shot 1] Eye-level 50mm portrait, locked camera for intimate eye contact. Center the whole head and both shoulders, framing down to the chest. Keep the face clear and sharp with natural skin texture and soft catchlights. Hands stay below frame. Quiet natural blinking, a tiny shift of the shoulders with breathing. {acting} End facing the lens, shoulders relaxed. The entire frame is free of writing, captions, subtitles, graphics and logos, from first to last frame.

overall_soundscape:
Use <Audio 1> exactly as supplied. No added dialogue, no other sounds.

non_diegetic_music:
N/A"""
    return {'model': 'MiniMax-H3', 'resolution': '2K', 'ratio': '9:16', 'duration': duration, 'content': [
        {'type': 'text', 'text': body},
        {'type': 'image_url', 'image_url': {'url': f'mm_file://{photo_id}'}, 'role': 'reference_image'},
        {'type': 'audio_url', 'audio_url': {'url': f'mm_file://{voice_id}'}, 'role': 'reference_audio'},
    ]}
