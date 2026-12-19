from mutagen import File as MutagenFile


def get_duration_seconds(file_path):
    try:
        audio = MutagenFile(file_path)
        if audio is not None and audio.info is not None:
            duration = float(audio.info.length)
            if duration > 0:
                return int(duration)
    except Exception:
        pass
    return None
