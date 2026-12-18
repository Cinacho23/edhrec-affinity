import { useEffect, useState } from "react";

import watchlist from "../config/commander-watchlist.json";
import { formatNumber } from "../lib/formatters";
import { fetchSiteJson } from "../lib/siteDataTransport.js";
import "./CommanderWatchPage.css";

const snapshotUrl = "https://raw.githubusercontent.com/Cinacho23/edhrec-affinity/codex/commander-watch-data/commander-watch.json";
const localTime = new Intl.DateTimeFormat("en-CA", {
  dateStyle: "medium", timeStyle: "short", timeZone: "America/Toronto",
});

function numberOrNull(value, minimum) {
  return Number.isSafeInteger(value) && value >= minimum ? value : null;
}

export default function CommanderWatchPage() {
  const [state, setState] = useState({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    fetchSiteJson(snapshotUrl, { signal: controller.signal, cache: "no-cache" })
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
        <p>EDHREC deck counts and global commander ranks. Checks run daily at midnight Toronto time.</p>
      </header>
      <section className="panel commander-watch" aria-label="Tracked commanders">
        {state.status === "loading" && <p role="status">Loading the latest counts…</p>}
        {state.status === "failed" && <p role="alert">The latest counts are temporarily unavailable.</p>}
        {state.status === "ready" && (
          <p className="muted">Checked <time dateTime={state.checkedAt}>{localTime.format(Date.parse(state.checkedAt))} Toronto time</time></p>
        )}
        <table className="commander-watch__table">
          <thead>
            <tr><th scope="col">Commander</th><th scope="col">EDHREC rank</th><th scope="col">Decks</th></tr>
          </thead>
          <tbody>
            {commanders.map(({ slug, name, rank, decks }) => (
              <tr key={slug}>
                <th scope="row"><a href={`https://edhrec.com/commanders/${slug}`}>{name}</a></th>
                <td>{rank == null ? "—" : `#${formatNumber(rank)}`}</td>
                <td>{formatNumber(decks)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
