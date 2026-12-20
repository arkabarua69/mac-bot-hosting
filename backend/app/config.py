from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    DATABASE_URL: str
    PROCESS_BACKEND: str = "docker"
    FRONTEND_DIR: str = ""
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""
    JWT_SECRET: str
    JWT_EXPIRE_MINUTES: int = 60
    FERNET_KEY: str
    DOCKER_HOST: str = "tcp://dockerproxy:2375"
    BOT_NETWORK: str = "gunjon_bots"
    BOT_IMAGE_PYTHON: str = "gunjon/runner-python:latest"
    BOT_IMAGE_NODE: str = "gunjon/runner-node:latest"
    GUNJON_DATA_DIR: str = "/data"
    GUNJON_HOST_DATA_DIR: str = "/data"
    EMAIL_VERIFICATION: bool = False
    ADMIN_EMAIL: str
    ADMIN_PASSWORD: str

settings = Settings()
