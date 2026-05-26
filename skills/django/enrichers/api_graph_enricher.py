import logging
from pathlib import Path
from core.graph.api_graph import ApiGraph
from skills.django.parser.url_parser import UrlConfig
from skills.django.parser.viewset_parser import DjangoViewSet
from skills.django.parser.serializer_parser import DjangoSerializer

logger = logging.getLogger(__name__)


class ApiGraphEnricher:
    """Builds the URL→ViewSet→Serializer→Model chain in the API graph."""

    def __init__(self, api_graph: ApiGraph):
        self._api = api_graph

    def enrich_urls(self, config: UrlConfig) -> None:
        for pattern in config.patterns:
            if not pattern.view_name:
                continue
            self._api.register_endpoint(
                url=pattern.pattern,
                viewset=pattern.view_name,
                file=str(pattern.file),
            )
        for router in config.routers:
            synthetic_url = f"/{router.prefix}/"
            self._api.register_endpoint(
                url=synthetic_url,
                viewset=router.viewset,
                file=str(config.file),
            )

    def enrich_viewset(self, vs: DjangoViewSet) -> None:
        if vs.serializer_class:
            self._api.register_serializer(
                viewset=vs.name,
                serializer=vs.serializer_class,
                file=str(vs.file),
            )
        logger.debug(f"[django] viewset enriched: {vs.name} → {vs.serializer_class}")

    def enrich_serializer(self, ser: DjangoSerializer) -> None:
        if ser.model:
            self._api.register_model(
                serializer=ser.name,
                model=ser.model,
                file=str(ser.file),
            )
        logger.debug(f"[django] serializer enriched: {ser.name} → {ser.model}")
