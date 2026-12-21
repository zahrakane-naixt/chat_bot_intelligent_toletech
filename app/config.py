from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    mongo_url: str
    db_name: str = "test"
    gemini_api_key: str
    # ID du modèle Gemini (ex. dans .env : GEMINI_MODEL=...). Pas de valeur par
    # défaut : on ne devine pas un identifiant de modèle.
    gemini_model: str  # réponses texte (generateContent), ex. gemini-3.8-flash
    # Surcharge de Google (503 "high demand", 504) : on réessaie le modèle principal,
    # puis on essaie ces modèles de secours dans l'ordre (liste séparée par des
    # virgules, vide pour désactiver).
    gemini_fallback_models: str = "gemini-3.7-flash,gemini-3.1-flash-lite"
    gemini_retries: int = 1  # nouvelles tentatives sur le modèle principal
    gemini_timeout_seconds: int = 20  # au-delà : erreur 504 et on passe au suivant

    # Messages vocaux : API Live (réponse audio uniquement côté Gemini)
    gemini_live_model: str = "gemini-3.8-live"
    voice_name: str | None = None  # voix prédéfinie Gemini, None = voix par défaut
    voice_max_seconds: int = 60  # durée max d'un message vocal entrant
    voice_timeout_seconds: int = 60  # délai max d'un échange vocal complet
    max_output_tokens: int = 1024

    # Journalisation. LOG_MESSAGES=true écrit dans les logs le texte des questions,
    # des réponses et les transcriptions vocales (données personnelles : à
    # laisser à false en production).
    log_level: str = "INFO"
    log_messages: bool = False

    # Mémoire de conversation
    history_max_turns: int = 6  # nombre d'échanges (user + assistant) conservés
    session_ttl_days: int = 7  # expiration automatique des sessions

    # Réduction des tokens : taille max d'un résultat d'outil envoyé au modèle
    tool_result_max_chars: int = 4000

    # Authentification : JWT émis par le backend Toletech (secret partagé)
    jwt_secret: str
    jwt_algorithm: str = "HS256"  # imposé côté serveur, jamais lu dans le token
    jwt_user_id_claims: list[str] = ["id", "_id", "userId", "sub"]
    jwt_leeway_seconds: int = 10  # tolérance d'horloge

    # DEV UNIQUEMENT : expose /dev/token et /dev/users pour générer des JWT.
    enable_dev_token: bool = False
    dev_token_ttl_minutes: int = 60

    # CORS : liste JSON dans .env, ex. ["https://app.toletech.com"]
    cors_allowed_origins: list[str] = []

    # Limitation de débit (par utilisateur et par processus)
    rate_limit_per_minute: int = 20

    class Config:
        env_file = ".env"


settings = Settings()
