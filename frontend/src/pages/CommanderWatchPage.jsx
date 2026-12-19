import { useEffect, useState } from "react";

import watchlist from "../config/commander-watchlist.json";
import { formatNumber } from "../lib/formatters";
import { fetchSiteJson } from "../lib/siteDataTransport.js";
import "./CommanderWatchPage.css";

const dataUrl = "https://raw.githubusercontent.com/Cinacho23/edhrec-affinity/codex/commander-watch-data/";
const localTime = new Intl.DateTimeFormat("en-CA", {
  dateStyle: "medium", timeStyle: "short", timeZone: "America/Toronto",
});
const localDate = new Intl.DateTimeFormat("en-CA", {
  dateStyle: "medium", timeZone: "America/Toronto",
});
const staleAfter = 60 * 24 * 60 * 60 * 1000;

function numberOrNull(value, minimum) {
  return Number.isSafeInteger(value) && value >= minimum ? value : null;
}

function PreviewCoverage({ progress, now }) {
  if (!progress) return "—";
  const saved = numberOrNull(progress.saved_previews, 0);
  const indexed = numberOrNull(progress.indexed_previews, 0);
  const unavailable = numberOrNull(progress.unavailable_previews, 0);
  const completed = Date.parse(progress.completed_at);
  const verified = Date.parse(progress.verified_at);
  const stale = Number.isFinite(verified) && now - verified >= staleAfter;
  if (Number.isFinite(completed) && saved > 0 && saved === indexed && unavailable === 0) {
    return <span className="commander-watch__coverage">
      <span className={stale ? "commander-watch__stale" : "commander-watch__complete"}>
        {stale ? "Stale" : <span role="img" aria-label="All indexed previews gathered">✓</span>}
      </span>
      <time dateTime={progress.completed_at}>{localDate.format(completed)}</time>
    </span>;
  }
  if (saved == null || indexed == null) return "—";
  return <span className="commander-watch__coverage">
    <span aria-label={`${formatNumber(saved)} of ${formatNumber(indexed)} indexed previews saved`}>
      {formatNumber(saved)} / {formatNumber(indexed)}
    </span>
    {unavailable > 0 ? <small className="muted">{formatNumber(unavailable)} unavailable</small> : null}
  </span>;
}

export default function CommanderWatchPage() {
  const [state, setState] = useState({ status: "loading" });
  const [coverage, setCoverage] = useState({});
  const [now] = useState(Date.now);

  useEffect(() => {
    const controller = new AbortController();
    const requestOptions = { signal: controller.signal, cache: "no-cache" };
    fetchSiteJson(`${dataUrl}commander-watch.json`, requestOptions)
      .then((snapshot) => {
        if (snapshot?.schema_version !== 1 || !Array.isArray(snapshot.commanders)
            || typeof snapshot.checked_at !== "string" || !Number.isFinite(Date.parse(snapshot.checked_at))) {
          throw new Error("Commander Watch snapshot is invalid");
        }
        const stats = new Map(snapshot.commanders.filter(Boolean).map((row) => [row.slug, row]));
        if (!controller.signal.aborted) setState({ status: "ready", checkedAt: snapshot.checked_at, stats });
      })
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: "failed" });
      });
    fetchSiteJson(`${dataUrl}commander-collection.json`, requestOptions)
      .then((snapshot) => {
        if (snapshot?.schema_version !== 1 || !Array.isArray(snapshot.commanders)) {
          throw new Error("Commander Watch collection snapshot is invalid");
        }
        const progress = new Map(snapshot.commanders.filter(Boolean).map((row) => [row.slug, row]));
        if (!controller.signal.aborted) setCoverage({ progress });
      })
      .catch(() => {
        if (!controller.signal.aborted) setCoverage({ unavailable: true });
      });
    return () => controller.abort();
  }, []);

  const commanders = watchlist.map(({ slug, name }) => {
    const stats = state.stats?.get(slug);
    return { slug, name, rank: numberOrNull(stats?.rank, 1), decks: numberOrNull(stats?.total_decks, 0) };
  }).sort((a, b) => (a.rank ?? Infinity) - (b.rank ?? Infinity) || a.name.localeCompare(b.name));

  return (
    <div className="page">
      <header className="page-header">
        <h1>Commander Watch</h1>
        <p>EDHREC counts and ranks refresh at midnight Toronto time. Preview coverage updates when the collector saves its progress.</p>
      </header>
      <section className="panel commander-watch" aria-label="Tracked commanders">
        {state.status === "loading" && <p role="status">Loading the latest counts…</p>}
        {state.status === "failed" && <p role="alert">The latest counts are temporarily unavailable.</p>}
        {coverage.unavailable && <p role="status">Preview coverage is temporarily unavailable.</p>}
        {state.status === "ready" && (
          <p className="muted">Checked <time dateTime={state.checkedAt}>{localTime.format(Date.parse(state.checkedAt))} Toronto time</time></p>
        )}
        <table className="commander-watch__table">
          <thead>
            <tr><th scope="col">Commander</th><th scope="col">EDHREC rank</th><th scope="col">Decks</th>
              <th scope="col">Preview collection</th></tr>
          </thead>
          <tbody>
            {commanders.map(({ slug, name, rank, decks }) => (
              <tr key={slug}>
                <th scope="row"><a href={`https://edhrec.com/commanders/${slug}`}>{name}</a></th>
                <td>{rank == null ? "—" : `#${formatNumber(rank)}`}</td>
                <td>{formatNumber(decks)}</td>
                <td><PreviewCoverage progress={coverage.progress?.get(slug)} now={now} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
