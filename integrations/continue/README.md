# Continue Integration

Continue can use Cortex as a **context provider** that returns structured metadata instead of raw file chunks.

## HTTP API (daemon running)

With `cortex start`:

| Endpoint | Use |
|----------|-----|
| `GET /api/metadata?path=` | File symbols |
| `GET /api/agent-context?path=&depth=2` | Agent-ready tree + connections |
| `GET /api/graph?limit=400` | Graph export |
| `GET /api/usages?name=` | Symbol usages |

## Custom provider

Copy [context_provider.js](./context_provider.js) into your Continue config and set:

```json
{
  "contextProviders": [
    {
      "name": "cortex",
      "params": {
        "baseUrl": "http://localhost:7070"
      }
    }
  ]
}
```

Requires `cortex start` in the same project.
