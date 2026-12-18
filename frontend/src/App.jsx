import { lazy, Suspense } from "react";
import { Routes, Route } from "react-router-dom";

import Layout from "./components/Layout";
import HomePage from "./pages/HomePage";
import CommanderSearchPage from "./pages/CommanderSearchPage";
import CommanderDetailPage from "./pages/CommanderDetailPage";
import CommanderWatchPage from "./pages/CommanderWatchPage";
import BuildDiscoveryPage from "./pages/BuildDiscoveryPage";
import GlobalLeaderboardPage from "./pages/GlobalLeaderboardPage";
import TagExplorerPage from "./pages/TagExplorerPage";
import SetExplorerPage from "./pages/SetExplorerPage";
import SetBracketsPage from "./pages/SetBracketsPage";
import ThemeBracketsPage from "./pages/ThemeBracketsPage";
import ThemeReportPage from "./pages/ThemeReportPage";
import ThemeTreePage from "./pages/ThemeTreePage";
import QuirkyBuildsPage from "./pages/QuirkyBuildsPage";
import MethodologyPage from "./pages/MethodologyPage";
import NotFoundPage from "./pages/NotFoundPage";

const SynergyDeckPage = lazy(() => import("./pages/SynergyDeckPage"));

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/commanders" element={<CommanderSearchPage />} />
        <Route path="/commanders/:commanderSlug" element={<CommanderDetailPage />} />
        <Route path="/commander-watch" element={<CommanderWatchPage />} />
        <Route path="/build-discovery" element={<BuildDiscoveryPage />} />
        <Route path="/synergy-deck" element={<Suspense fallback={<p className="page" role="status">Loading Synergy Deck…</p>}><SynergyDeckPage /></Suspense>} />
        <Route path="/leaderboard" element={<GlobalLeaderboardPage />} />
        <Route path="/tags" element={<TagExplorerPage />} />
        <Route path="/sets" element={<SetExplorerPage />} />
        <Route path="/brackets" element={<SetBracketsPage />} />
        <Route path="/brackets/:setCode" element={<SetBracketsPage />} />
        <Route path="/theme-brackets" element={<ThemeBracketsPage />} />
        <Route path="/theme-brackets/:themeSlug" element={<ThemeBracketsPage />} />
        <Route path="/theme-report" element={<ThemeReportPage />} />
        <Route path="/theme-tree" element={<ThemeTreePage />} />
        <Route path="/quirky-builds" element={<QuirkyBuildsPage />} />
        <Route path="/methodology" element={<MethodologyPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
