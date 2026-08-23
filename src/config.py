from dataclasses import dataclass
from pathlib import Path
import os
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    api: dict
    etl: dict
    db_dsn: str
    access_token: str | None


def load_settings() -> Settings:
    with open(ROOT / "config.yaml", "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)

    db_dsn = (
        f"host={os.getenv('DB_HOST', 'localhost')} "
        f"port={os.getenv('DB_PORT', '5432')} "
        f"dbname={os.getenv('DB_NAME', 'meli_etl')} "
        f"user={os.getenv('DB_USER', 'meli')} "
        f"password={os.getenv('DB_PASSWORD', 'meli')}"
    )
    return Settings(
        api=cfg["api"],
        etl=cfg["etl"],
        db_dsn=db_dsn,
        access_token=os.getenv("MELI_ACCESS_TOKEN") or None,
    )
