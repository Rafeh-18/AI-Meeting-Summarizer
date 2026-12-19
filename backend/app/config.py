import os
from datetime import timedelta


BASE_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..")
)


def _read_optional_int(name, default):
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return None


class Config:
    ENV = os.getenv("FLASK_ENV", "development").strip().lower()
    IS_PRODUCTION = ENV == "production"
    AUTO_CREATE_SCHEMA = os.getenv(
        "AUTO_CREATE_SCHEMA", "false" if IS_PRODUCTION else "true"
    ).strip().lower() in {"1", "true", "yes", "on"}

    GROQ_API_KEY = os.getenv("GROQ_API_KEY")
    GROQ_CHAT_MODEL = os.getenv("GROQ_CHAT_MODEL", "llama-3.3-70b-versatile")
    GROQ_TRANSCRIPTION_MODEL = os.getenv(
        "GROQ_TRANSCRIPTION_MODEL", "whisper-large-v3-turbo"
    )
    GROQ_TRANSCRIPTION_MAX_BYTES = int(
        os.getenv("GROQ_TRANSCRIPTION_MAX_BYTES", str(24 * 1024 * 1024))
    )
    GROQ_TRANSCRIPTION_CHUNK_SECONDS = int(
        os.getenv("GROQ_TRANSCRIPTION_CHUNK_SECONDS", "600")
    )
    GROQ_TRANSCRIPTION_OVERLAP_SECONDS = float(
        os.getenv("GROQ_TRANSCRIPTION_OVERLAP_SECONDS", "5")
    )
    PROCESSING_STALE_TIMEOUT_SECONDS = _read_optional_int(
        "PROCESSING_STALE_TIMEOUT_SECONDS", 12 * 60 * 60
    )
    MAX_PROCESSING_ATTEMPTS = _read_optional_int("MAX_PROCESSING_ATTEMPTS", 3)

    UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads"))
    PDF_FOLDER = os.getenv("PDF_FOLDER", os.path.join(BASE_DIR, "reports"))

    MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_BYTES
    MAX_MEETING_TITLE_LENGTH = int(os.getenv("MAX_MEETING_TITLE_LENGTH", "255"))
    MAX_MEETING_DURATION_SECONDS = int(
        os.getenv("MAX_MEETING_DURATION_SECONDS", str(6 * 60 * 60))
    )

    ALLOWED_EXTENSIONS = {
        "mp3",
        "wav",
        "m4a",
        "mp4",
        "mov",
        "webm",
        "ogg"
    }


    SECRET_KEY = os.getenv("SECRET_KEY")


    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL", "postgresql+psycopg://clario:clario@localhost:5432/clario_db"
    )


    SQLALCHEMY_TRACK_MODIFICATIONS = False


    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")


    JWT_TOKEN_LOCATION = ["cookies"]

    JWT_ACCESS_COOKIE_NAME = "access_token"

    JWT_REFRESH_COOKIE_NAME = "refresh_token"

    JWT_COOKIE_SECURE = IS_PRODUCTION

    # Vercel and Render are different sites. Production cookies therefore
    # need SameSite=None and Secure; local development remains convenient.
    JWT_COOKIE_SAMESITE = "None" if IS_PRODUCTION else "Lax"

    JWT_COOKIE_CSRF_PROTECT = True
    JWT_COOKIE_HTTPONLY = True
    JWT_CSRF_IN_COOKIES = True

    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        hours=1
    )

    JWT_REFRESH_TOKEN_EXPIRES = timedelta(
        days=30
    )


    CORS_ORIGINS = tuple(
        origin.strip().rstrip("/")
        for origin in os.getenv(
            "FRONTEND_ORIGINS", os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
        ).split(",")
        if origin.strip()
    )

    @classmethod
    def validate(cls):
        """Fail closed in production while keeping local development usable."""
        errors = []
        if not cls.CORS_ORIGINS:
            errors.append("FRONTEND_ORIGINS must contain at least one origin")
        if "*" in cls.CORS_ORIGINS:
            errors.append("FRONTEND_ORIGINS cannot contain wildcard origins")
        if cls.IS_PRODUCTION:
            auto_create_override = os.getenv("AUTO_CREATE_SCHEMA", "").strip().lower()
            if auto_create_override in {"1", "true", "yes", "on"}:
                errors.append("AUTO_CREATE_SCHEMA must be disabled in production")
            if any(not origin.startswith("https://") for origin in cls.CORS_ORIGINS):
                errors.append("Production FRONTEND_ORIGINS must use HTTPS")
            for name, value in (
                ("SECRET_KEY", cls.SECRET_KEY),
                ("JWT_SECRET_KEY", cls.JWT_SECRET_KEY),
                ("GROQ_API_KEY", cls.GROQ_API_KEY),
                ("DATABASE_URL", os.getenv("DATABASE_URL")),
            ):
                if not value or len(value) < 32 and name != "DATABASE_URL":
                    errors.append(f"{name} must be set to a strong production value")
            if not cls.JWT_COOKIE_SECURE or cls.JWT_COOKIE_SAMESITE != "None":
                errors.append("Production JWT cookies must be Secure and SameSite=None")
        else:
            cls.SECRET_KEY = cls.SECRET_KEY or "local-only-secret-change-me-32"
            cls.JWT_SECRET_KEY = cls.JWT_SECRET_KEY or "local-only-jwt-secret-change-me-32"
        if (
            cls.MAX_UPLOAD_BYTES <= 0
            or cls.MAX_MEETING_DURATION_SECONDS <= 0
            or cls.GROQ_TRANSCRIPTION_MAX_BYTES <= 0
            or cls.GROQ_TRANSCRIPTION_CHUNK_SECONDS <= 0
            or cls.GROQ_TRANSCRIPTION_OVERLAP_SECONDS < 0
            or cls.GROQ_TRANSCRIPTION_OVERLAP_SECONDS
            >= cls.GROQ_TRANSCRIPTION_CHUNK_SECONDS
        ):
            errors.append("Upload and meeting limits must be positive")
        if cls.PROCESSING_STALE_TIMEOUT_SECONDS is None:
            errors.append("PROCESSING_STALE_TIMEOUT_SECONDS must be an integer")
        elif cls.PROCESSING_STALE_TIMEOUT_SECONDS <= 0:
            errors.append("PROCESSING_STALE_TIMEOUT_SECONDS must be positive")
        if cls.MAX_PROCESSING_ATTEMPTS is None:
            errors.append("MAX_PROCESSING_ATTEMPTS must be an integer")
        elif cls.MAX_PROCESSING_ATTEMPTS <= 0:
            errors.append("MAX_PROCESSING_ATTEMPTS must be positive")
        if errors:
            raise RuntimeError("Invalid application configuration: " + "; ".join(errors))
