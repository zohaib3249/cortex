import ast
import logging
from dataclasses import asdict
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class _DictProxy:
    """Thin wrapper so persisted dicts behave like dataclass objects in skill methods."""

    def __init__(self, d: dict):
        self._d = d

    def __getattr__(self, name: str):
        try:
            return self._d[name]
        except KeyError:
            raise AttributeError(name)

    def __repr__(self):
        return f"_DictProxy({self._d!r})"


class DjangoSkill(Skill):
    name = "django"
    version = "0.2.0"
    languages = ["python"]
    file_patterns = ["*.py"]
    default_ignores = [
        "**/migrations/",
        "staticfiles/",
        "media/",
        "static/admin/",
        "static/rest_framework/",
        "**/__pycache__/",
        "**/*.pyc",
    ]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._api_enricher = None
        self._model_enricher = None
        self._skill_store: SkillIndexStore | None = None
        self._models: dict[str, object] = {}
        self._serializers: dict[str, object] = {}
        self._viewsets: dict[str, object] = {}
        self._url_configs: list = []
        self._signals: list = []
        self._apiviews: list = []
        self._function_views: list = []
        self._api_chains: list[dict] = []

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        self._load_persisted()

        # See LoaderCore.passive — when another cortex process owns the
        # repo, skip our watcher registration and graph replay so we
        # don't double-write or contend on SQLite.
        passive = bool(getattr(core, "passive", False))

        if not passive:
            from skills.django.watchers.django_watcher import DjangoWatcher
            from core.watcher.dispatcher import get_registry

            self._watcher = DjangoWatcher(self)
            get_registry().register(self._watcher.on_file_change)

            if hasattr(core, "_graph_engine") and core._graph_engine:
                from skills.django.enrichers.api_graph_enricher import ApiGraphEnricher
                from skills.django.enrichers.model_graph_enricher import ModelGraphEnricher
                self._api_enricher = ApiGraphEnricher(core._graph_engine.api)
                self._model_enricher = ModelGraphEnricher(core._graph_engine._storage)
                self._replay_persisted_to_graph()
        else:
            logger.info("django skill registered passively — daemon owns writes")

    def _load_persisted(self) -> None:
        if not self._skill_store:
            return
        data = self._skill_store.load("django")
        if not data:
            return
        self._api_chains = data.get("api_chains", [])
        # Restore in-memory indexes from persisted dicts so tools work without reindex
        for name, m in data.get("models", {}).items():
            if isinstance(m, dict):
                self._models[name] = _DictProxy(m)
        for name, s in data.get("serializers", {}).items():
            if isinstance(s, dict):
                self._serializers[name] = _DictProxy(s)
        for name, vs in data.get("viewsets", {}).items():
            if isinstance(vs, dict):
                self._viewsets[name] = _DictProxy(vs)
        # Restore url_configs so chain_builder can resolve include() across
        # files on daemon restart. We wrap nested patterns/routers in
        # _DictProxy so attribute access (`p.include_target`, `r.viewset`,
        # …) keeps working identically to the dataclass case.
        for raw_cfg in data.get("url_configs", []):
            if not isinstance(raw_cfg, dict):
                continue
            restored = dict(raw_cfg)
            restored["patterns"] = [_DictProxy(p) for p in raw_cfg.get("patterns", []) if isinstance(p, dict)]
            restored["routers"] = [_DictProxy(r) for r in raw_cfg.get("routers", []) if isinstance(r, dict)]
            self._url_configs.append(_DictProxy(restored))

    def _replay_persisted_to_graph(self) -> None:
        """Re-emit URL → ViewSet → Serializer → Model nodes into the shared
        graph from already-restored in-memory state.

        Why this matters: ApiGraphEnricher's enrich_* methods only run when
        the Django watcher parses a `.py` file. On a regular daemon restart
        the watcher doesn't re-parse — it loads the snapshot. But the
        snapshot's URL/viewset nodes were only ever added by enrich_*, so
        if they got missed once, they're missed forever. This method
        rebuilds them deterministically from `api_chains` + `viewsets` +
        `serializers` (all of which we already persist).
        """
        if not self._api_enricher:
            return
        # If we have url_configs (post-restart with include() resolution
        # support), rebuild api_chains in-memory so we get the resolved
        # downstream views, not stale `view='include'` stubs. Otherwise
        # fall back to whatever's persisted.
        if self._url_configs:
            from skills.django.parser.chain_builder import build_api_chains
            try:
                self._api_chains = build_api_chains(
                    self._url_configs,
                    self._viewsets,
                    self._serializers,
                    self._models,
                    self._apiviews,
                    self._function_views,
                )
            except Exception as e:
                logger.debug("rebuild api_chains during replay failed: %s", e)

        # 1. URL → ViewSet edges from api_chains. Skip stubs whose view is
        # still `include` (chain resolution couldn't follow it — typically
        # because the included module wasn't indexed yet). For those, we'd
        # rather have NO edge than a misleading url→`include` edge.
        for chain in self._api_chains or []:
            url = chain.get("url")
            view = chain.get("view") or chain.get("viewset")
            file = chain.get("file") or chain.get("viewset_file") or ""
            if not url or not view:
                continue
            if view in ("include", "?") or view.endswith(".urls"):
                continue
            try:
                self._api_enricher._api.register_endpoint(url, view, file)
            except Exception as e:
                logger.debug("replay register_endpoint(%s, %s) failed: %s", url, view, e)
        # 2. ViewSet → Serializer edges from each viewset's serializer_class.
        for name, vs in self._viewsets.items():
            ser = self._attr(vs, "serializer_class")
            file = self._attr(vs, "file") or ""
            if not ser:
                continue
            try:
                self._api_enricher._api.register_serializer(name, str(ser), str(file))
            except Exception as e:
                logger.debug("replay register_serializer(%s, %s) failed: %s", name, ser, e)
        # 3. Serializer → Model edges from each serializer's model.
        for name, s in self._serializers.items():
            model = self._attr(s, "model")
            file = self._attr(s, "file") or ""
            if not model:
                continue
            try:
                self._api_enricher._api.register_model(name, str(model), str(file))
            except Exception as e:
                logger.debug("replay register_model(%s, %s) failed: %s", name, model, e)
        logger.info(
            "django: replayed %d api_chains, %d viewsets, %d serializers into graph",
            len(self._api_chains or []), len(self._viewsets), len(self._serializers),
        )

    def _persist(self) -> None:
        if not self._skill_store:
            return
        from skills.django.parser.chain_builder import build_api_chains, summarize_django_index

        self._api_chains = build_api_chains(
            self._url_configs,
            self._viewsets,
            self._serializers,
            self._models,
            self._apiviews,
            self._function_views,
        )
        summary = summarize_django_index(
            self._models,
            self._serializers,
            self._viewsets,
            self._api_chains,
            self._signals,
        )
        self._skill_store.save(
            "django",
            {
                "summary": summary,
                "api_chains": self._api_chains,
                "models": {k: self._model_dict(v) for k, v in list(self._models.items())[:200]},
                "viewsets": {k: self._viewset_dict(v) for k, v in list(self._viewsets.items())[:200]},
                "serializers": {k: self._serializer_dict(v) for k, v in list(self._serializers.items())[:200]},
                # Persist url_configs (serialized) so include() resolution
                # survives daemon restart — without this, _url_configs was
                # empty on reload and chain_builder couldn't follow includes.
                "url_configs": [self._url_config_dict(c) for c in self._url_configs],
            },
        )

    def _url_config_dict(self, cfg) -> dict:
        """Serialize a UrlConfig to a plain dict for JSON persistence.
        Handles both dataclass + already-restored _DictProxy shapes."""
        # If it's already a dict-shaped restored config, pass through.
        if isinstance(cfg, dict):
            return cfg
        try:
            return {
                "file": str(cfg.file),
                "patterns": [
                    {
                        "pattern": p.pattern,
                        "view_name": p.view_name,
                        "name": p.name,
                        "namespace": p.namespace,
                        "file": str(p.file) if p.file else None,
                        "include_target": getattr(p, "include_target", None),
                    }
                    for p in cfg.patterns
                ],
                "routers": [
                    {"prefix": r.prefix, "viewset": r.viewset, "basename": r.basename}
                    for r in cfg.routers
                ],
                "includes": list(cfg.includes),
            }
        except Exception:
            return {}

    @staticmethod
    def _attr(obj, name, default=None):
        """Get attribute from dataclass or dict/proxy."""
        if isinstance(obj, dict):
            return obj.get(name, default)
        return getattr(obj, name, default)

    def _model_dict(self, m) -> dict:
        # m may be a dataclass or a _DictProxy / plain dict (restored from index)
        if isinstance(m, (_DictProxy, dict)):
            d = m._d if isinstance(m, _DictProxy) else m
            return d  # already serialized form
        return {
            "name": m.name,
            "file": str(m.file),
            "line": m.line,
            "docstring": m.docstring,
            "fields": [{"name": f.name, "type": f.field_type} for f in m.fields],
            "relationships": [
                {"name": r.name, "type": r.relation_type, "to": r.to_model}
                for r in m.relationships
            ],
            "meta": m.meta_options,
        }

    def _viewset_dict(self, vs) -> dict:
        if isinstance(vs, (_DictProxy, dict)):
            d = vs._d if isinstance(vs, _DictProxy) else vs
            return d
        return {
            "name": vs.name,
            "file": str(vs.file),
            "line": vs.line,
            "docstring": vs.docstring,
            "bases": vs.bases,
            "queryset": vs.queryset,
            "serializer_class": vs.serializer_class,
            "permission_classes": vs.permission_classes,
            "filter_backends": vs.filter_backends,
            "actions": [asdict(a) for a in vs.actions],
        }

    def _serializer_dict(self, ser) -> dict:
        if isinstance(ser, (_DictProxy, dict)):
            d = ser._d if isinstance(ser, _DictProxy) else ser
            return d
        return {
            "name": ser.name,
            "file": str(ser.file),
            "model": ser.model,
            "fields_declaration": ser.fields_declaration,
            "fields": [asdict(f) for f in ser.fields],
            "nested": ser.nested,
            "validators": ser.validators,
        }

    def get_tools(self) -> list:
        from skills.django.tools.django_tools import make_django_tools
        return make_django_tools(self)

    def get_enrichers(self) -> list:
        enrichers = []
        if self._api_enricher:
            enrichers.append(self._api_enricher)
        if self._model_enricher:
            enrichers.append(self._model_enricher)
        return enrichers

    def get_cluster_seeders(self, storage, graph) -> list:
        """Django-specific cluster seeders. Loaded only when this skill is
        active. Core never imports any of these directly."""
        from skills.django.clusters.viewset_clusterer import ViewsetClusterer
        from skills.django.clusters.apiview_clusterer import ApiViewClusterer
        from skills.django.clusters.model_usage_clusterer import ModelUsageClusterer
        return [
            ViewsetClusterer(storage),
            ApiViewClusterer(storage),
            ModelUsageClusterer(storage),
        ]

    def discover_apps(self) -> list:
        """Each directory under the project that contains apps.py or
        models.py is treated as a Django app. Returns dicts {name, path}."""
        if not self._core:
            return []
        from pathlib import Path
        repo = Path(self._core.config.repo_path).resolve()
        out: list[dict] = []
        # Walk the project for apps.py files (Django's app marker).
        # Bounded by skip-dirs: don't follow into node_modules / .venv etc.
        SKIP = {".git", ".venv", "node_modules", "__pycache__", ".cortex", "dist", "build"}
        for apps_py in repo.rglob("apps.py"):
            if any(part in SKIP for part in apps_py.parts):
                continue
            app_dir = apps_py.parent
            # Derive a dotted name from path relative to repo.
            try:
                rel = app_dir.relative_to(repo)
            except ValueError:
                continue
            name = ".".join(rel.parts) or app_dir.name
            out.append({"name": name, "path": str(app_dir)})
        return out

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    async def on_file_deleted(self, event: ChangeEvent) -> None:
        self._purge_file(event.path)

    def _purge_file(self, path: Path) -> None:
        path = path.resolve()
        self._models = {k: v for k, v in self._models.items() if Path(v.file).resolve() != path}
        self._serializers = {k: v for k, v in self._serializers.items() if Path(v.file).resolve() != path}
        self._viewsets = {k: v for k, v in self._viewsets.items() if Path(v.file).resolve() != path}
        self._url_configs = [c for c in self._url_configs if Path(c.file).resolve() != path]
        self._signals = [s for s in self._signals if Path(s.file).resolve() != path]
        self._apiviews = [v for v in self._apiviews if Path(v.file).resolve() != path]
        self._function_views = [v for v in self._function_views if Path(v.file).resolve() != path]
        if self._skill_store:
            self._skill_store.remove_file("django", path)
        self._persist()

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)

    def index_models(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.model_parser import ModelParser
        for m in ModelParser().parse(tree, file):
            self._models[m.name] = m
            if self._model_enricher:
                self._model_enricher.enrich(m)
        self._persist()

    def index_serializers(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.serializer_parser import SerializerParser
        for s in SerializerParser().parse(tree, file):
            self._serializers[s.name] = s
            if self._api_enricher:
                self._api_enricher.enrich_serializer(s)
        self._persist()

    def index_viewsets(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.viewset_parser import ViewSetParser
        from skills.django.parser.apiview_parser import ApiViewParser

        for vs in ViewSetParser().parse(tree, file):
            self._viewsets[vs.name] = vs
            if self._api_enricher:
                self._api_enricher.enrich_viewset(vs)

        apiviews, fviews = ApiViewParser().parse(tree, file)
        self._apiviews.extend(apiviews)
        self._function_views.extend(fviews)
        self._persist()

    def index_urls(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.url_parser import UrlParser
        config = UrlParser().parse(tree, file)
        self._url_configs.append(config)
        if self._api_enricher:
            self._api_enricher.enrich_urls(config)
        self._persist()

    def index_signals(self, tree: ast.Module, file: Path) -> None:
        from skills.django.parser.signal_parser import SignalParser
        connections, _ = SignalParser().parse(tree, file)
        self._signals.extend(connections)
        self._persist()

    def get_endpoint_payload(self, url: str) -> dict:
        for chain in self._api_chains:
            if url in chain.get("url", "") or chain.get("url", "") in url:
                return chain
        return {"url": url, "error": "No matching route in index — run cortex reindex with django skill active"}

    def trace_request_flow(self, url: str) -> dict:
        payload = self.get_endpoint_payload(url)
        if payload.get("model"):
            model = self._models.get(payload["model"])
            if model and not payload.get("model_fields"):
                payload["model_fields"] = [
                    {"name": f.name, "type": f.field_type, "kwargs": f.kwargs}
                    for f in model.fields
                ]
                payload["model_docstring"] = model.docstring
                payload["model_relationships"] = [
                    {"name": r.name, "relation": r.relation_type, "to": r.to_model}
                    for r in model.relationships
                ]
        payload["all_matching_routes"] = [
            c for c in self._api_chains
            if url in c.get("url", "") or c.get("url", "") in url
        ][:10]
        return payload

    def find_model_exposure(self, model_name: str) -> list[dict]:
        return [
            {
                "url": c.get("url"),
                "method": c.get("method"),
                "viewset": c.get("viewset"),
                "serializer": c.get("serializer"),
                "permissions": c.get("permissions"),
            }
            for c in self._api_chains
            if c.get("model") == model_name
        ]

    def get_serializer_fields(self, name: str) -> dict:
        ser = self._serializers.get(name)
        if not ser:
            return {"error": f"Serializer '{name}' not found"}
        return self._serializer_dict(ser)

    def get_model_fields(self, name: str) -> dict:
        model = self._models.get(name)
        if not model:
            return {"error": f"Model '{name}' not found"}
        return self._model_dict(model)

    def list_urls(self) -> list[dict]:
        return self._api_chains

    def find_signal_receivers(self, signal_name: str) -> list[dict]:
        return [
            {"signal": s.signal, "receiver": s.receiver, "sender": s.sender, "file": str(s.file), "line": s.line}
            for s in self._signals if s.signal == signal_name
        ]

    def get_project_slice(self) -> dict:
        """Compact django slice for project context."""
        return {
            "counts": {
                "models": len(self._models),
                "serializers": len(self._serializers),
                "viewsets": len(self._viewsets),
                "routes": len(self._api_chains),
            },
            "api_routes": self._api_chains[:25],
        }


SKILL_CLASS = DjangoSkill
