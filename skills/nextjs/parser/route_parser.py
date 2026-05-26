import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AppRoute:
    path: str
    file: Path
    route_type: str  # page | layout | loading | error


class RouteParser:
    """Infers App Router routes from file paths under app/."""

    def parse(self, path: Path, source: str) -> list[AppRoute]:
        routes = []
        parts = path.parts
        if "app" not in parts:
            return routes
        try:
            idx = parts.index("app")
            segments = list(parts[idx + 1 :])
        except ValueError:
            return routes

        if not segments:
            return routes

        filename = segments[-1]
        route_segments = segments[:-1]
        url_parts = []
        for seg in route_segments:
            if seg.startswith("(") and seg.endswith(")"):
                continue
            if seg.startswith("@"):
                continue
            url_parts.append(seg)

        route_type = "page"
        if filename == "layout.tsx" or filename == "layout.ts":
            route_type = "layout"
        elif filename.startswith("page."):
            route_type = "page"
        elif filename.startswith("loading."):
            route_type = "loading"
        elif filename.startswith("error."):
            route_type = "error"
        else:
            return routes

        url = "/" + "/".join(url_parts) if url_parts else "/"
        routes.append(AppRoute(path=url, file=path, route_type=route_type))
        return routes
