from openai import OpenAI
from flask import current_app


def transcribe_audio(file_path):
    client = OpenAI(api_key=current_app.config["OPENAI_API_KEY"])
    with open(file_path, "rb") as audio_file:
        result = client.audio.transcriptions.create(
            model="whisper-1",
            file=audio_file,
        )
    return result.text