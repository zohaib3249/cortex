import ast
import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class DjangoSkill(Skill):
    name = "django"
    version = "0.1.0"
    languages = ["python"]
    file_patterns = ["*.py"]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._api_enricher = None
        self._model_enricher = None
        # In-memory indexes populated by parsers
        self._models: dict[str, object] = {}       # name → DjangoModel
        self._serializers: dict[str, object] = {}  # name → DjangoSerializer
        self._viewsets: dict[str, object] = {}     # name → DjangoViewSet
        self._url_configs: list = []
        self._signals: list = []

    def register(self, core) -> None:
        self._core = core

        from skills.django.watchers.django_watcher import DjangoWatcher
        from core.watcher.dispatcher import get_registry

        self._watcher = DjangoWatcher(self)
        get_registry().register(self._watcher.on_file_change)

        # Set up enrichers if graph engine available
        if hasattr(core, "_graph_engine") and core._graph_engine:
            from skills.django.enrichers.api_graph_enricher import ApiGraphEnricher
            from skills.django.enrichers.model_graph_enricher import ModelGraphEnricher
            self._api_enricher = ApiGraphEnricher(core._graph_engine.api)
            self._model_enricher = ModelGraphEnricher(core._graph_engine._storage)

    def get_tools(self) -> list:
        from skills.django.tools.django_tools import make_django_tools
        return make_django_tools(self)

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)

    # ── Indexing methods called by DjangoWatcher ──────────────────────────

    def index_models(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.model_parser import ModelParser
        models = ModelParser().parse(tree, file)
        for m in models:
            self._models[m.name] = m
            if self._model_enricher:
                self._model_enricher.enrich(m)
        logger.debug(f"[django] indexed {len(models)} models from {file.name}")

    def index_serializers(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.serializer_parser import SerializerParser
        serializers = SerializerParser().parse(tree, file)
        for s in serializers:
            self._serializers[s.name] = s
            if self._api_enricher:
                self._api_enricher.enrich_serializer(s)
        logger.debug(f"[django] indexed {len(serializers)} serializers from {file.name}")

    def index_viewsets(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.viewset_parser import ViewSetParser
        viewsets = ViewSetParser().parse(tree, file)
        for vs in viewsets:
            self._viewsets[vs.name] = vs
            if self._api_enricher:
                self._api_enricher.enrich_viewset(vs)
        logger.debug(f"[django] indexed {len(viewsets)} viewsets from {file.name}")

    def index_urls(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.url_parser import UrlParser
        config = UrlParser().parse(tree, file)
        self._url_configs.append(config)
        if self._api_enricher:
            self._api_enricher.enrich_urls(config)
        logger.debug(f"[django] indexed {len(config.patterns)} URL patterns from {file.name}")

    def index_signals(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.signal_parser import SignalParser
        connections, _ = SignalParser().parse(tree, file)
        self._signals.extend(connections)
        logger.debug(f"[django] indexed {len(connections)} signal connections from {file.name}")

    # ── Tool handlers ─────────────────────────────────────────────────────

    def get_endpoint_payload(self, url: str) -> dict:
        result = {"url": url, "viewset": None, "serializer": None, "model": None, "permissions": []}

        for config in self._url_configs:
            for pattern in config.patterns:
                if url in pattern.pattern or pattern.pattern in url:
                    result["viewset"] = pattern.view_name
                    break
            for router in config.routers:
                if url.strip("/").startswith(router.prefix):
                    result["viewset"] = router.viewset
                    break

        if result["viewset"]:
            vs_name = result["viewset"].split(".")[-1]
            vs = self._viewsets.get(vs_name)
            if vs:
                result["permissions"] = vs.permission_classes
                result["serializer"] = vs.serializer_class
                if vs.serializer_class:
                    ser = self._serializers.get(vs.serializer_class)
                    if ser:
                        result["model"] = ser.model
                        result["serializer_fields"] = [
                            {"name": f.name, "type": f.field_type, "read_only": f.read_only}
                            for f in ser.fields
                        ]
        return result

    def trace_request_flow(self, url: str) -> dict:
        payload = self.get_endpoint_payload(url)
        if payload.get("model"):
            model = self._models.get(payload["model"])
            if model:
                payload["model_fields"] = [
                    {"name": f.name, "type": f.field_type} for f in model.fields
                ]
                payload["model_relationships"] = [
                    {"name": r.name, "relation": r.relation_type, "to": r.to_model}
                    for r in model.relationships
                ]
        return payload

    def find_model_exposure(self, model_name: str) -> list[dict]:
        exposures = []
        for ser_name, ser in self._serializers.items():
            if ser.model == model_name:
                for vs_name, vs in self._viewsets.items():
                    if vs.serializer_class == ser_name:
                        for config in self._url_configs:
                            for pattern in config.patterns:
                                if vs_name in pattern.view_name:
                                    exposures.append({
                                        "url": pattern.pattern,
                                        "viewset": vs_name,
                                        "serializer": ser_name,
                                        "permissions": vs.permission_classes,
                                    })
                            for router in config.routers:
                                if router.viewset == vs_name:
                                    exposures.append({
                                        "url": f"/{router.prefix}/",
                                        "viewset": vs_name,
                                        "serializer": ser_name,
                                        "permissions": vs.permission_classes,
                                    })
        return exposures

    def get_serializer_fields(self, name: str) -> dict:
        ser = self._serializers.get(name)
        if not ser:
            return {"error": f"Serializer '{name}' not found"}
        return {
            "name": ser.name,
            "model": ser.model,
            "fields_meta": ser.fields_declaration,
            "fields": [{"name": f.name, "type": f.field_type, "read_only": f.read_only,
                         "write_only": f.write_only, "required": f.required, "source": f.source}
                        for f in ser.fields],
            "validators": ser.validators,
            "nested_serializers": ser.nested,
        }

    def get_model_fields(self, name: str) -> dict:
        model = self._models.get(name)
        if not model:
            return {"error": f"Model '{name}' not found"}
        return {
            "name": model.name,
            "file": str(model.file),
            "bases": model.bases,
            "meta": model.meta_options,
            "fields": [{"name": f.name, "type": f.field_type, **f.kwargs} for f in model.fields],
            "relationships": [{"name": r.name, "type": r.relation_type, "to": r.to_model, **r.kwargs}
                               for r in model.relationships],
        }

    def list_urls(self) -> list[dict]:
        patterns = []
        for config in self._url_configs:
            for p in config.patterns:
                patterns.append({"pattern": p.pattern, "view": p.view_name, "name": p.name, "file": str(p.file)})
            for r in config.routers:
                patterns.append({"pattern": f"/{r.prefix}/", "view": r.viewset, "name": r.basename, "type": "router"})
        return patterns

    def find_signal_receivers(self, signal_name: str) -> list[dict]:
        return [
            {"signal": s.signal, "receiver": s.receiver, "sender": s.sender, "file": str(s.file), "line": s.line}
            for s in self._signals if s.signal == signal_name
        ]


SKILL_CLASS = DjangoSkill
