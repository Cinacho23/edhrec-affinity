import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import BuildDiscoveryCards from "../components/BuildDiscoveryCards";
import CommanderName from "../components/CommanderName";
import { loadBuildStyleIndex, loadCommanderIndex } from "../lib/api";
import { getCommanderCards } from "../lib/commanderPreview";
import { formatBuildShare, getBuildCollectionProgress, getBuildPackageDisplayOrder, getBuildSourceFreshness, getBuildThemeEvidence, getCurrentBuildDiscoveryCommanders, getPackageBracketLabel, getSupportedThemes } from "../lib/buildStyleUtils";
import {
  BUILD_DISCOVERY_SORT_OPTIONS,
  DEFAULT_BUILD_DISCOVERY_FILTERS,
  buildDiscoverySearchParams,
  filterBuildDiscoveryCommanders,
  getBuildDiscoveryFilterErrors,
  getBuildDiscoveryPackageTags,
  getBuildDiscoverySignalCaptured,
  matchesBuildDiscoveryPackageTag,
  readBuildDiscoveryFilters,
} from "../lib/buildDiscoveryFilters";
import { formatNumber } from "../lib/formatters";
import "./BuildDiscoveryPage.css";

function reportDate(value) {
  const date = new Date(value);
  return value && Number.isFinite(date.getTime())
    ? date.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "America/Toronto" })
    : "Date unavailable";
}

const RANGE_FILTERS = [
  { title: "Auto-selected packages", minKey: "minPackages", maxKey: "maxPackages" },
  { title: "Analyzed unique decks", minKey: "minAnalyzed", maxKey: "maxAnalyzed" },
  { title: "Total EDHREC decks", minKey: "minTotalDecks", maxKey: "maxTotalDecks" },
  { title: "Tag profiles", minKey: "minProfiles", maxKey: "maxProfiles" },
  { title: "Weighted card signal captured (%)", minKey: "minSignalCaptured", maxKey: "maxSignalCaptured",
    max: 100, step: "any", inputMode: "decimal",
    description: "Uses the unrounded Auto-model fit, from 0–100%. Reports without this measurement are excluded when a bound is set." },
];
const PAGE_SIZE = 50;

function NumberRange({ title, minKey, maxKey, filters, onChange, max, step = "1", inputMode = "numeric", description }) {
  const noteId = description ? `build-discovery-${minKey}-note` : undefined;
  return <fieldset className="build-discovery-range">
    <legend>{title}</legend>
    <div>
      <label htmlFor={`build-discovery-${minKey}`}>Minimum
        <input id={`build-discovery-${minKey}`} aria-label={`Minimum ${title.toLowerCase()}`} aria-describedby={noteId} type="number" min="0" max={max} step={step} inputMode={inputMode} placeholder="Any" value={filters[minKey]} onChange={(event) => onChange(minKey, event.target.value)} />
      </label>
      <label htmlFor={`build-discovery-${maxKey}`}>Maximum
        <input id={`build-discovery-${maxKey}`} aria-label={`Maximum ${title.toLowerCase()}`} aria-describedby={noteId} type="number" min="0" max={max} step={step} inputMode={inputMode} placeholder="Any" value={filters[maxKey]} onChange={(event) => onChange(maxKey, event.target.value)} />
      </label>
    </div>
    {description ? <p id={noteId} className="muted">{description}</p> : null}
  </fieldset>;
}

function PackageSummaries({ commander, selectedTag }) {
  if (!Array.isArray(commander.packages)) {
    return commander.package_count > 0 ? <p className="muted build-discovery-card__package-note">Package tags and brackets are unavailable in this summary. Open the report for details.</p> : null;
  }
  if (!commander.packages.length) return null;
  return <details className="build-discovery-card__packages">
    <summary>
      <span>{formatNumber(commander.packages.length)} {commander.packages.length === 1 ? "package" : "packages"} · tags &amp; brackets</span>
      <span className="build-discovery-card__package-toggle" aria-hidden="true" />
    </summary>
    <p className="muted build-discovery-card__package-note">Most sampled deck members first; original package numbers preserved.</p>
    <ul>{getBuildPackageDisplayOrder(commander.packages).map(({ pkg, index }) => {
      const tags = getSupportedThemes(pkg);
      const bracket = getPackageBracketLabel(pkg.generated_deck);
      return <li key={pkg.id ?? index}>
        <div className="build-discovery-card__package-heading"><strong>Package {index + 1}</strong><span className={bracket ? "build-discovery-card__bracket" : "muted"}>{bracket || "Bracket unavailable"}</span></div>
        {Number.isSafeInteger(pkg.member_count) && pkg.member_count >= 0 ? <p className="muted build-discovery-card__package-note">{formatNumber(pkg.member_count)} sampled decks</p> : null}
        <div className="build-discovery-card__tags">{tags.length ? tags.map((tag) => {
          const matched = selectedTag && matchesBuildDiscoveryPackageTag(tag, selectedTag);
          const evidence = getBuildThemeEvidence(tag);
          return <span key={tag.tag_slug || tag.tag_name} className={matched ? "build-discovery-card__tag--matched" : undefined}
            data-support-tier={evidence.tier || undefined} title={`${matched ? "Matches selected package tag. " : ""}${evidence.tooltip}`}>
            {tag.tag_name || tag.tag_slug}{evidence.note ? <small> · {evidence.note}</small> : null}
          </span>;
        }) : <span className="muted">No supported tag label</span>}</div>
      </li>;
    })}</ul>
  </details>;
}

export default function BuildDiscoveryPage() {
  const [state, setState] = useState({ loading: true, commanders: [], error: null });
  const [cardCatalog, setCardCatalog] = useState(new Map());
  const catalogRequest = useRef(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = useMemo(() => readBuildDiscoveryFilters(searchParams), [searchParams]);
  const pendingFilters = useRef(filters);
  const [page, setPage] = useState(1);
  useEffect(() => { pendingFilters.current = filters; }, [filters]);
  useEffect(() => {
    const controller = new AbortController();
    loadBuildStyleIndex({ signal: controller.signal }).then(
      (index) => {
        if (!controller.signal.aborted) setState({ loading: false, commanders: getCurrentBuildDiscoveryCommanders(index), error: null });
      },
      (error) => {
        if (!controller.signal.aborted) setState({ loading: false, commanders: [], error: error.message });
      },
    );
    return () => controller.abort();
  }, []);
  useEffect(() => {
    // Older discovery indexes omit images. One local catalog request supplies
    // all visible tiles without fetching a separate report for each commander.
    if (!state.commanders.some((commander) =>
      !getCommanderCards(commander).some((card) => card.faces.length))) return;
    let active = true;
    catalogRequest.current ||= loadCommanderIndex();
    catalogRequest.current.then((data) => {
      const rows = Array.isArray(data) ? data : data?.rows || [];
      if (active) setCardCatalog(new Map(rows.map((row) => [row.commander_slug, row])));
    }).catch(() => { /* Card previews can still resolve lazily when opened. */ });
    return () => { active = false; };
  }, [state.commanders]);

  const filterErrors = getBuildDiscoveryFilterErrors(filters);
  const packageTags = useMemo(() => getBuildDiscoveryPackageTags(state.commanders), [state.commanders]);
  const selectedPackageTag = filters.packageTag && (packageTags.find((tag) => tag.value === filters.packageTag)
    || packageTags.find((tag) => matchesBuildDiscoveryPackageTag({ tag_slug: tag.value, tag_name: tag.label }, filters.packageTag)));
  const matching = useMemo(() => filterBuildDiscoveryCommanders(state.commanders, filters), [state.commanders, filters]);
  const pageCount = Math.max(1, Math.ceil(matching.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const firstIndex = (currentPage - 1) * PAGE_SIZE;
  const visible = matching.slice(firstIndex, firstIndex + PAGE_SIZE);
  const hasChanges = Object.entries(DEFAULT_BUILD_DISCOVERY_FILTERS).some(([key, value]) => filters[key] !== value);
  const textualSort = filters.sortBy === "commander_name";
  const dateSort = filters.sortBy === "generated_at";

  function updateFilter(key, value) {
    // Router navigation can commit after the next control changes. Merge into
    // the latest selection so quick edits cannot overwrite another field.
    pendingFilters.current = { ...pendingFilters.current, [key]: value };
    setSearchParams(buildDiscoverySearchParams(pendingFilters.current), { replace: true });
    setPage(1);
  }

  function resetFilters() {
    pendingFilters.current = DEFAULT_BUILD_DISCOVERY_FILTERS;
    setSearchParams({}, { replace: true });
    setPage(1);
  }

  return <section className="page build-discovery-page">
    <div className="page-header">
      <h1>Build Discovery Archive</h1>
      <p>Browse previously published card packages and example lists. Follow new decklist collection on <Link to="/commander-watch">Commander Watch</Link> or browse <Link to="/synergy-deck">Synergy Decks</Link>.</p>
    </div>

    {state.loading ? <p className="muted" role="status">Loading archived reports…</p> : null}
    {state.error ? <p className="error-message" role="alert">Could not load the archive. {state.error}</p> : null}
    {state.commanders.length ? <>
      <section className="filter-panel build-discovery-filters" aria-labelledby="build-discovery-filter-heading">
        <div className="filter-panel-header">
          <div><h2 id="build-discovery-filter-heading">Find a commander</h2><p className="muted">Leave a bound blank for any value.</p></div>
          <button type="button" onClick={resetFilters} disabled={!hasChanges}>Reset filters</button>
        </div>
        <div className="filter-grid build-discovery-filters__search">
          <label htmlFor="build-discovery-search">Commander name
            <input id="build-discovery-search" type="search" value={filters.query} onChange={(event) => updateFilter("query", event.target.value)} placeholder="Search commander name…" />
          </label>
          <label htmlFor="build-discovery-sort">Sort by
            <select id="build-discovery-sort" aria-label="Sort by" value={filters.sortBy} onChange={(event) => updateFilter("sortBy", event.target.value)}>
              {BUILD_DISCOVERY_SORT_OPTIONS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
          </label>
          <label htmlFor="build-discovery-direction">Order
            <select id="build-discovery-direction" aria-label="Order" value={filters.direction} onChange={(event) => updateFilter("direction", event.target.value)}>
              <option value="desc">{textualSort ? "Z–A" : dateSort ? "Newest first" : "Highest first"}</option>
              <option value="asc">{textualSort ? "A–Z" : dateSort ? "Oldest first" : "Lowest first"}</option>
            </select>
          </label>
        </div>
        <div className="build-discovery-filters__package-tag">
          <label htmlFor="build-discovery-package-tag">Package tag
            <select id="build-discovery-package-tag" aria-describedby="build-discovery-package-tag-note" value={selectedPackageTag?.value || filters.packageTag} onChange={(event) => updateFilter("packageTag", event.target.value)}>
              <option value="">All package tags</option>
              {filters.packageTag && !selectedPackageTag ? <option value={filters.packageTag}>{filters.packageTag} · unavailable in the archive</option> : null}
              {packageTags.map((tag) => <option key={tag.value} value={tag.value}>{tag.label} ({formatNumber(tag.count)} {tag.count === 1 ? "commander" : "commanders"})</option>)}
            </select>
          </label>
          <p id="build-discovery-package-tag-note" className="muted">Show commanders with this main tag on at least one auto-selected package. Supporting tags do not qualify. Expand package details to see tags and brackets.</p>
        </div>
        <div className="build-discovery-filters__ranges">
          {RANGE_FILTERS.map((range) => <NumberRange key={range.minKey} {...range} filters={filters} onChange={updateFilter} />)}
        </div>
        <div className="filter-grid">
          <label htmlFor="build-discovery-status">Analysis result
            <select id="build-discovery-status" aria-label="Analysis result" value={filters.status} onChange={(event) => updateFilter("status", event.target.value)}>
              <option value="all">All reports</option><option value="fitted">Packages discovered</option><option value="insufficient_data">Insufficient usable evidence</option>
            </select>
          </label>
          <label htmlFor="build-discovery-coverage">Deck index coverage
            <select id="build-discovery-coverage" aria-label="Deck index coverage" value={filters.coverage} onChange={(event) => updateFilter("coverage", event.target.value)}>
              <option value="all">Any coverage</option><option value="complete">Full index checked</option><option value="partial">Partial index coverage</option><option value="unknown">Coverage unknown</option>
            </select>
          </label>
          <label htmlFor="build-discovery-freshness">Source checks
            <select id="build-discovery-freshness" aria-label="Source checks" value={filters.freshness} onChange={(event) => updateFilter("freshness", event.target.value)}>
              <option value="all">Any source age</option><option value="fresh">Recently checked</option><option value="needs_refresh">Older or incomplete checks</option><option value="unknown">Source age unknown</option>
            </select>
          </label>
        </div>
        <p className="build-discovery-filters__note muted">Analyzed decks are usable unique lists; total decks are EDHREC’s commander population. Tag profiles count the source tag pages compared. Coverage measures previews checked, independently of source age. Filters stay in the page URL when you open a report or share this view.</p>
        {filterErrors.length ? <div className="error-message" role="alert">{filterErrors.map((error) => <p key={error}>{error}</p>)}</div> : null}
      </section>
      <div className="build-discovery-results">
        <p className="muted" aria-live="polite">{matching.length ? `Showing ${formatNumber(firstIndex + 1)}–${formatNumber(firstIndex + visible.length)} of ${formatNumber(matching.length)} matching reports` : "0 matching reports"} · {formatNumber(state.commanders.length)} archived reports available</p>
        {pageCount > 1 ? <nav className="build-discovery-pagination" aria-label="Build report pages">
          <button type="button" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}>Previous</button>
          <span>Page {formatNumber(currentPage)} of {formatNumber(pageCount)}</span>
          <button type="button" disabled={currentPage >= pageCount} onClick={() => setPage(currentPage + 1)}>Next</button>
        </nav> : null}
      </div>
      <div className="build-discovery-grid">{visible.map((commander) => {
        const freshness = getBuildSourceFreshness(commander.collection);
        const progress = getBuildCollectionProgress(commander.collection);
        const cardDetails = { ...cardCatalog.get(commander.commander_slug), ...commander };
        const signalCaptured = getBuildDiscoverySignalCaptured(commander);
        return <article className="panel build-discovery-card" key={commander.commander_slug}>
        <h2><CommanderName commander={cardDetails} className="build-discovery-card__name" /></h2>
        <BuildDiscoveryCards commander={cardDetails} />
        <div className="build-discovery-card__stats">
          <div><strong>{formatNumber(commander.package_count)}</strong><span>Auto-selected {commander.package_count === 1 ? "package" : "packages"}</span></div>
          <div><strong>{formatNumber(commander.profile_count)}</strong><span>tag profiles</span></div>
          <div><strong>{formatNumber(commander.unique_decks)}</strong><span>analyzed decks</span></div>
        </div>
        <p className="build-discovery-card__signal">Weighted card signal captured: <strong>{signalCaptured === null ? "unavailable" : formatBuildShare(signalCaptured, 1)}</strong></p>
        <PackageSummaries commander={commander} selectedTag={filters.packageTag} />
        {commander.status !== "fitted" ? <p className="muted">{commander.profile_count > 0
          ? "Tag profile comparisons available; deck evidence is insufficient to fit packages."
          : "Insufficient data for tag comparisons or packages."}</p> : null}
        <div className="build-discovery-card__sources">
          <span>{formatNumber(commander.total_edhrec_decks)} total EDHREC decks</span>
          <strong>{progress.targetMet ? "Full index checked recently" : progress.label}</strong>
          {progress.deckDataStale ? <strong className="build-discovery-card__stale">Deck data is stale · refresh due</strong> : null}
          {progress.known ? <span>{formatNumber(progress.attempted)} / {formatNumber(progress.frame)} previews attempted</span> : null}
          {progress.unavailable > 0 ? <span>{formatNumber(progress.unavailable)} previews unavailable or unreadable</span> : null}
          <span>{freshness.label}{freshness.versionsVerified && freshness.oldestVerifiedAt
            ? ` · oldest verification ${reportDate(freshness.oldestVerifiedAt)}`
            : freshness.oldestSourceAt ? ` · oldest download ${reportDate(freshness.oldestSourceAt)}` : ""}</span>
        </div>
        <div className="build-discovery-card__footer"><span>Analysis built {reportDate(commander.generated_at)}</span><Link to={`/commanders/${encodeURIComponent(commander.commander_slug)}`}>Explore report →</Link></div>
      </article>; })}</div>
      {!matching.length ? <div className="panel build-discovery-empty"><p className="muted">{filterErrors.length ? "Correct the filter ranges to see matching reports." : "No archived reports match these filters. Try another package tag, widen a range, or clear the search."}</p><button type="button" onClick={resetFilters}>Reset filters</button></div> : null}
    </> : !state.loading && !state.error ? <p className="muted">No archived reports are available.</p> : null}
  </section>;
}
