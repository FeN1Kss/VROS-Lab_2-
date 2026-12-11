from dependency_injector import containers, providers

from src.configs.settings import load_settings
from src.services.app.sessions import SessionService
from src.services.persistence.engine import init_engine
from src.services.persistence.repository import SessionRepository


class Container(containers.DeclarativeContainer):
    wiring_config = containers.WiringConfiguration(modules=["src.services.api.routes"])

    settings = providers.Singleton(load_settings)
    engine = providers.Resource(init_engine, settings=settings)
    repository = providers.Singleton(SessionRepository, engine=engine)
    sessions = providers.Singleton(SessionService, repository=repository)
