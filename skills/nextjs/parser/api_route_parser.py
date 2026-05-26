import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ApiRoute:
    path: str
    file: Path
    line: int
    methods: list[str] = field(default_factory=list)


class ApiRouteParser:
    def parse(self, path: Path, source: str) -> list[ApiRoute]:
        if "app" not in path.parts or "api" not in path.parts:
            if "pages" not in path.parts or "api" not in path.parts:
                return []
        parts = path.parts
        url_parts = []
        if "app" in parts:
            idx = parts.index("app")
            segs = parts[idx + 1 : -1]
            url_parts = [s for s in segs if not (s.startswith("(") and s.endswith(")"))]
        elif "pages" in parts:
            idx = parts.index("pages")
            segs = parts[idx + 1 : -1]
            url_parts = list(segs)

        route_path = "/api/" + "/".join(url_parts) if url_parts else "/api"
        methods = []
        for m in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            if re.search(rf"\bexport\s+(?:async\s+)?function\s+{m}\b", source):
                methods.append(m)
        if not methods and re.search(r"\bexport\s+async\s+function\s+handler\b", source):
            methods = ["handler"]
        if not methods:
            return []
        return [
            ApiRoute(
                path=route_path,
                file=path,
                line=1,
                methods=methods,
            )
        ]
