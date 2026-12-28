import { cwaInfo, type CwaStatsTab, type StatsRange } from '$lib/api/admin';
import { SERVICES } from './palette';
import { alignDaily, dayList, addDays, serviceDaily, todayUtc } from './shape';

type Fetch = typeof fetch;

/** The page's four spine tabs; the history tabs open Machinery with that log selected. */
export type View = 'activity' | 'library' | 'api' | 'machinery';
export const HISTORY_TABS = ['imports', 'conversions', 'enforcement', 'enforcement_paths', 'epub_fixer', 'epub_fixer_fixes'];

export function viewOf(tab: string): { view: View; log: string } {
	if (tab === 'activity' || tab === 'library' || tab === 'api') return { view: tab, log: 'all' };
	if (HISTORY_TABS.includes(tab)) return { view: 'machinery', log: tab };
	return { view: 'machinery', log: 'all' };
}

export type LedgerItem = { key: string; label: string; total: number; month: number[]; color: string };

/**
 * The all-time totals with a 30-day sparkline each. Cached for a minute so moving between
 * tabs does not re-run the library queries; Refresh clears it.
 */
let cached: { at: number; value: Promise<LedgerItem[]> } | null = null;
export function clearLedger() {
	cached = null;
}
export function loadLedger(fetch: Fetch, totals: Record<string, number>): Promise<LedgerItem[]> {
	if (cached && Date.now() - cached.at < 60_000) return cached.value;
	const value = (async () => {
		const month = { days: 30 } as const;
		const [system, library, imports] = await Promise.all([
			cwaInfo.statsTab('system', month, { fetch }).catch(() => null),
			cwaInfo.statsTab('library', month, { fetch }).catch(() => null),
			cwaInfo.statsTab('imports', { per_page: 1 }, { fetch }).catch(() => null)
		]);
		const daily = serviceDaily(system?.service_daily);
		const days = daily?.days ?? dayList(addDays(todayUtc(), -29), todayUtc());
		const of = (service: string) => daily?.services.find((s) => s.service === service)?.counts ?? days.map(() => 0);
		const color = (tab: string) => SERVICES.find((s) => s.tab === tab)!.color;
		return [
			{ key: 'books', label: 'Books in library', total: totals.total_books ?? 0, month: alignDaily(library?.library_growth, days), color: '#c7922e' },
			{ key: 'epub_fixes', label: 'EPUB fixes', total: totals.epub_fixes ?? 0, month: of('epub_fixes'), color: color('epub_fixer') },
			{ key: 'imports', label: 'Imports', total: imports?.total ?? 0, month: of('imports'), color: color('imports') },
			{ key: 'enforcement', label: 'Enforcements', total: totals.cwa_enforcement ?? 0, month: of('enforcement'), color: color('enforcement') },
			{ key: 'conversions', label: 'Conversions', total: totals.cwa_conversions ?? 0, month: of('conversions'), color: color('conversions') }
		];
	})();
	cached = { at: Date.now(), value };
	value.catch(() => (cached = null));
	return value;
}

export type HistoryRow = Record<string, unknown> & { _service: string };

/** Machinery's "All" log: the newest rows of the four services, merged by time. */
export async function loadAllHistory(fetch: Fetch, n = 12): Promise<HistoryRow[]> {
	const pages = await Promise.all(
		SERVICES.map((s) =>
			cwaInfo
				.statsTab(s.tab, { per_page: n }, { fetch })
				.then((d: CwaStatsTab): HistoryRow[] => (d.items ?? []).map((r) => ({ ...r, _service: s.tab })))
				.catch(() => [] as HistoryRow[])
		)
	);
	return pages
		.flat()
		.sort((a, b) => String(b.timestamp ?? '').localeCompare(String(a.timestamp ?? '')))
		.slice(0, n * 2);
}

export type { StatsRange };
