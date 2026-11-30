"""Strategy Factory for S4 Multi-Client Accounting Suite."""

from typing import Dict, Type
from sqlmodel import Session, select

from app.strategies.base import BaseAutomationStrategy
from app.strategies.dynamic_blueprint import DynamicBlueprintStrategy
from app.models.db_models import ClientOrganization
from app.db.session import get_engine
from app.utils.logging import get_logger

logger = get_logger("strategy.factory")


class StrategyFactory:
    """Resolves and instantiates the appropriate automation strategy for a client."""

    _REGISTRY: Dict[str, Type[BaseAutomationStrategy]] = {}

    @classmethod
    def register(cls, client_id: str, strategy_class: Type[BaseAutomationStrategy]):
        """Dynamically registers a custom automation strategy for a client."""
        cls._REGISTRY[client_id.strip().lower()] = strategy_class
        logger.info(f"Registered custom automation strategy for client: {client_id}")

    @classmethod
    def get(cls, client_id: str) -> BaseAutomationStrategy:
        """Returns instantiated automation strategy for the given client_id, resolving universal DynamicBlueprint."""
        cleaned_id = client_id.strip().lower()

        # 1. Check dynamically registered custom strategies
        strategy_class = cls._REGISTRY.get(cleaned_id)
        if strategy_class:
            c_name = cleaned_id.replace('_', ' ').title()
            try:
                return strategy_class(client_id=cleaned_id, client_name=c_name)
            except TypeError:
                return strategy_class()

        # 2. Check Database for ClientOrganization profile to run Dynamic Blueprint
        try:
            with Session(get_engine()) as session:
                client = session.exec(select(ClientOrganization).where(ClientOrganization.id == cleaned_id)).first()
                if client:
                    pipeline_count = len(client.pipelines) if client.pipelines else 0
                    logger.info(f"Instantiating Dynamic Blueprint Strategy for client '{client.name}' ({client.id}) with {pipeline_count} pipeline(s)")
                    return DynamicBlueprintStrategy(client)
        except Exception as e:
            logger.warning(f"Error querying client profile from database: {e}")

        # 3. Universal Fallback: instantiate clean DynamicBlueprint with a transient organization model
        c_name = cleaned_id.replace('_', ' ').title()
        fallback_client = ClientOrganization(
            id=cleaned_id,
            name=c_name,
            pipelines=[],
            agents=[],
        )
        logger.info(f"Instantiating clean Dynamic Blueprint Strategy for unregistered client '{c_name}' ({cleaned_id})")
        return DynamicBlueprintStrategy(fallback_client)

    @classmethod
    def list_available_strategies(cls) -> Dict[str, str]:
        """Returns dictionary of registered client strategies."""
        return {k: v.__name__ for k, v in cls._REGISTRY.items()}

