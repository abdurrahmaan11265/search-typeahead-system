// Suggestion dropdown. Highlights the active item (keyboard nav) and shows the cache
// node / hit-miss badge so the distributed cache is visible in the UI.
export default function Suggestions({ items, activeIndex, onPick, meta }) {
  if (!items || items.length === 0) return null;
  return (
    <div className="dropdown">
      {meta && meta.node && (
        <div className="dropdown-meta">
          {meta.cache === "hit" ? "⚡ cache hit" : "DB miss"} ·{" "}
          {meta.node.replace("redis://", "")} · {meta.ranking}
        </div>
      )}
      <ul>
        {items.map((s, i) => (
          <li
            key={s.query}
            className={i === activeIndex ? "active" : ""}
            onMouseDown={(e) => {
              e.preventDefault();
              onPick(s.query);
            }}
          >
            <span className="q">{s.query}</span>
            {typeof s.count === "number" && <span className="c">{s.count.toLocaleString()}</span>}
            {typeof s.score === "number" && <span className="c score">🔥 {s.score}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}
