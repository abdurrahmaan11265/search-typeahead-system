// Thin wrapper around the backend API. Uses same-origin relative paths (the Vite dev
// server proxies them to FastAPI).

export async function fetchSuggestions(prefix, ranking = "basic") {
  const res = await fetch(
    `/suggest?q=${encodeURIComponent(prefix)}&ranking=${ranking}`
  );
  if (!res.ok) throw new Error(`suggest failed: ${res.status}`);
  return res.json();
}

export async function fetchTrending() {
  const res = await fetch("/trending");
  if (!res.ok) throw new Error(`trending failed: ${res.status}`);
  return res.json();
}

export async function submitSearch(query) {
  const res = await fetch("/search", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query }),
  });
  if (!res.ok) throw new Error(`search failed: ${res.status}`);
  return res.json();
}
