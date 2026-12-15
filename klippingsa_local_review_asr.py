"""Transcribe the reviewed WAV with the channel's cached Whisper model."""
import json
from pathlib import Path
import subprocess
import sys

from klippingsa_daily_slots import remaining_timeout
from newsroom.common import file_sha


def transcribe_review_audio(storage, audio, expected_sha, *, deadline=None):
    path = storage.input(audio)
    tool = Path(__file__).resolve()
    run = subprocess.run([sys.executable, '-B', str(tool), str(storage.root), str(path), expected_sha],
                         capture_output=True, check=True, timeout=remaining_timeout(deadline, 600), cwd=storage.root)
    result = json.loads(run.stdout)
    if result['audio_sha256'] != expected_sha or not isinstance(result.get('text'), str):
        raise ValueError('Local review transcript was not bound to the rendered audio')
    return result


def main(root, audio, expected_sha):
    from klippingsa_drama_research import _audio_transcript
    from klippingsa_story_paths import Storage

    storage = Storage(Path(root))
    path = storage.input(audio)
    if file_sha(path) != expected_sha:
        raise ValueError('Rendered speech changed before transcription')
    for model in ('base', 'small.en'):
        if storage.input(f'cache/models/faster-whisper-{model}/model.bin').is_file():
            break
    else:
        raise ValueError('No cached local Whisper model')
    result = _audio_transcript(path, storage, model_name=model)
    if result['source_sha256'] != expected_sha or file_sha(path) != expected_sha:
        raise ValueError('Rendered speech changed during transcription')
    transcript = ' '.join(segment['text'] for segment in result['segments']).strip()
    print(json.dumps({'text': transcript, 'audio_sha256': expected_sha, 'model': f'local-faster-whisper-{model}'}))


if __name__ == '__main__':
    main(*sys.argv[1:])
