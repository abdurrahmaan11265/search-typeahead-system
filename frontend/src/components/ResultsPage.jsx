// Search results page shown after a submission. The backend returns a dummy
// "Searched" response (per the spec), so we render a confirmation + the echoed query.
export default function ResultsPage({ result, onBack }) {
  if (!result) return null;
  return (
    <div className="results">
      <button className="back" onClick={onBack}>
        ← back
      </button>
      <h2>Results for “{result.query}”</h2>
      <p className="muted">
        Server response: <code>{result.message}</code> · this submission updated the
        query count (batched) and the trending window.
      </p>
      <div className="result-card">
        <p>
          This is a demo results page. In a real product this would render matched
          documents; here the focus is the typeahead data path (suggestions, caching,
          trending, batched writes).
        </p>
      </div>
    </div>
  );
}
