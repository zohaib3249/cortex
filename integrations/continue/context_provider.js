/**
 * Continue custom context provider — queries Cortex HTTP API.
 * https://docs.continue.dev/customization/context-providers
 */
async function provideContext(items, options) {
  const baseUrl = options?.baseUrl || "http://localhost:7070";
  const query = items?.map((i) => i.content).join(" ").trim() || "";
  const pathMatch = query.match(/[\w./-]+\.(py|tsx?|jsx?)/);
  const path = pathMatch ? pathMatch[0] : null;

  if (path) {
    const r = await fetch(
      `${baseUrl}/api/agent-context?path=${encodeURIComponent(path)}&depth=2`
    );
    if (r.ok) {
      const data = await r.json();
      return [
        {
          name: "Cortex file context",
          description: path,
          content: JSON.stringify(data, null, 2),
        },
      ];
    }
  }

  if (query.length > 2) {
    const sym = query.split(/\s+/).pop();
    const r = await fetch(`${baseUrl}/api/symbols?name=${encodeURIComponent(sym)}`);
    if (r.ok) {
      const data = await r.json();
      return [
        {
          name: "Cortex symbols",
          description: sym,
          content: JSON.stringify(data, null, 2),
        },
      ];
    }
  }

  const status = await fetch(`${baseUrl}/api/status`);
  if (status.ok) {
    const s = await status.json();
    return [
      {
        name: "Cortex status",
        description: "Repository index summary",
        content: JSON.stringify(s, null, 2),
      },
    ];
  }

  return [
    {
      name: "Cortex",
      description: "Daemon not reachable",
      content: "Start Cortex with: cortex start",
    },
  ];
}

module.exports = { provideContext };
