import os
import socket
from dataclasses import dataclass

from sqlalchemy.engine import URL


@dataclass(frozen=True)
class Settings:
    postgres_user: str
    postgres_password: str
    postgres_host: str
    postgres_port: int
    postgres_db: str
    db_pool_size: int
    pod_name: str
    healthcheck_timeout: float

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


def load_settings() -> Settings:
    return Settings(
        postgres_user=os.environ["POSTGRES_USER"],
        postgres_password=os.environ["POSTGRES_PASSWORD"],
        postgres_host=os.environ["POSTGRES_HOST"],
        postgres_port=int(os.environ["POSTGRES_PORT"]),
        postgres_db=os.environ["POSTGRES_DB"],
        db_pool_size=int(os.environ.get("DB_POOL_SIZE", "10")),
        pod_name=os.environ.get("POD_NAME") or socket.gethostname(),
        healthcheck_timeout=float(os.environ.get("HEALTHCHECK_TIMEOUT", "2")),
    )
