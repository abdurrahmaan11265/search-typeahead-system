import { useCallback, useEffect, useRef, useState } from "react";
import { fetchSuggestions, fetchTrending, submitSearch } from "./api";
import Suggestions from "./components/Suggestions";
import Trending from "./components/Trending";
import ResultsPage from "./components/ResultsPage";

const DEBOUNCE_MS = 150;

export default function App() {
  const [query, setQuery] = useState("");
  const [suggestions, setSuggestions] = useState([]);
  const [meta, setMeta] = useState(null);
  const [trending, setTrending] = useState([]);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [ranking, setRanking] = useState("recency");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [focused, setFocused] = useState(false);

  const debounceRef = useRef(null);
  const reqIdRef = useRef(0);

  // Load trending on mount and refresh periodically.
  useEffect(() => {
    let alive = true;
    const load = () =>
      fetchTrending()
        .then((d) => alive && setTrending(d.trending || []))
        .catch(() => {});
    load();
    const t = setInterval(load, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  // Debounced suggestion fetch. A monotonic request id guards against out-of-order
  // responses overwriting a newer query's results.
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const q = query.trim();
    if (!q) {
      setSuggestions([]);
      setMeta(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    debounceRef.current = setTimeout(async () => {
      const myId = ++reqIdRef.current;
      try {
        const data = await fetchSuggestions(q, ranking);
        if (myId !== reqIdRef.current) return; // stale response
        setSuggestions(data.suggestions || []);
        setMeta({ node: data.node, cache: data.cache, ranking: data.ranking });
        setError(null);
      } catch (e) {
        if (myId !== reqIdRef.current) return;
        setError("Could not load suggestions");
        setSuggestions([]);
      } finally {
        if (myId === reqIdRef.current) setLoading(false);
      }
    }, DEBOUNCE_MS);
    return () => clearTimeout(debounceRef.current);
  }, [query, ranking]);

  const runSearch = useCallback(async (q) => {
    const text = (q ?? "").trim();
    if (!text) return;
    setQuery(text);
    setSuggestions([]);
    setActiveIndex(-1);
    setFocused(false);
    try {
      const res = await submitSearch(text);
      setResult(res);
      fetchTrending().then((d) => setTrending(d.trending || [])).catch(() => {});
    } catch (e) {
      setError("Search failed");
    }
  }, []);

  // Keyboard navigation over the suggestion list.
  const onKeyDown = (e) => {
    if (!suggestions.length) {
      if (e.key === "Enter") runSearch(query);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((i) => (i + 1) % suggestions.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((i) => (i <= 0 ? suggestions.length - 1 : i - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      const pick = activeIndex >= 0 ? suggestions[activeIndex].query : query;
      runSearch(pick);
    } else if (e.key === "Escape") {
      setSuggestions([]);
      setActiveIndex(-1);
    }
  };

  const showDropdown = focused && query.trim() && suggestions.length > 0;
  const showTrending = focused && !query.trim() && trending.length > 0;

  if (result) {
    return (
      <div className="app">
        <Header />
        <ResultsPage result={result} onBack={() => setResult(null)} />
      </div>
    );
  }

  return (
    <div className="app">
      <Header />
      <div className="search-wrap">
        <div className="search-row">
          <input
            className="search-input"
            type="text"
            value={query}
            placeholder="Search products, brands…"
            autoFocus
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIndex(-1);
            }}
            onKeyDown={onKeyDown}
            onFocus={() => setFocused(true)}
            onBlur={() => setTimeout(() => setFocused(false), 120)}
          />
          <button className="go" onClick={() => runSearch(query)}>
            Search
          </button>
        </div>

        <div className="ranking-toggle">
          ranking:
          {["basic", "recency"].map((r) => (
            <label key={r}>
              <input
                type="radio"
                name="ranking"
                checked={ranking === r}
                onChange={() => setRanking(r)}
              />
              {r}
            </label>
          ))}
          {loading && <span className="spinner">loading…</span>}
          {error && <span className="error">{error}</span>}
        </div>

        {showDropdown && (
          <Suggestions
            items={suggestions}
            activeIndex={activeIndex}
            onPick={runSearch}
            meta={meta}
          />
        )}
        {showTrending && <Trending items={trending} onPick={runSearch} />}
      </div>

      {!focused && <Trending items={trending} onPick={runSearch} />}
    </div>
  );
}

function Header() {
  return (
    <header className="header">
      <h1>🔎 Search Typeahead</h1>
      <p className="muted">
        Prefix suggestions · distributed cache (consistent hashing) · recency-aware
        trending · batched writes
      </p>
    </header>
  );
}
