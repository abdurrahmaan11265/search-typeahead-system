// Trending searches shown by default (empty search box). Clicking one runs that search.
export default function Trending({ items, onPick }) {
  if (!items || items.length === 0) return null;
  return (
    <div className="trending">
      <h3>🔥 Trending searches</h3>
      <ol>
        {items.map((t) => (
          <li key={t.query} onClick={() => onPick(t.query)}>
            <span className="q">{t.query}</span>
            {typeof t.score === "number" && <span className="c">{t.score}</span>}
            {typeof t.count === "number" && <span className="c">{t.count.toLocaleString()}</span>}
          </li>
        ))}
      </ol>
    </div>
  );
}
