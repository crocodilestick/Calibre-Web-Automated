import { cwaInfo, type CwaStatsTab, type StatsRange } from '$lib/api/admin';
import { apiLoad } from '$lib/load';
import { loadAllHistory, loadLedger, viewOf, type HistoryRow } from '$lib/stats/load';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, url, depends }) => {
	depends('admin:stats');
	const q = url.searchParams;
	const tab = q.get('tab') || 'activity';
	const { view, log } = viewOf(tab);
	const daysRaw = q.get('days') || '30';
	const startDate = q.get('start_date');
	const endDate = q.get('end_date');
	// A custom range (both dates, YYYY-MM-DD) wins over ?days=, as the API reads them.
	const range: StatsRange =
		startDate && endDate
			? { start_date: startDate, end_date: endDate }
			: { days: daysRaw === 'all' ? 'all' : Number(daysRaw) || 30 };
	const userId = q.get('user_id');
	if (userId && view === 'activity') range.user_id = Number(userId);
	const page = Number(q.get('page')) || 1;
	const [summary, status] = await apiLoad(() =>
		Promise.all([cwaInfo.stats({ fetch }), cwaInfo.status({ fetch }).catch(() => null)])
	);
	// Totals and sparklines stream in after the page shows.
	const ledger = loadLedger(fetch, summary.totals);

	// A bad tab or range is shown on the page rather than replacing it with an error.
	let tabData: CwaStatsTab | null = null;
	let history: CwaStatsTab | null = null;
	let allHistory: HistoryRow[] | null = null;
	let tabError = '';
	try {
		if (view === 'machinery') {
			[tabData, history, allHistory] = await Promise.all([
				cwaInfo.statsTab('system', range, { fetch }).catch(() => null),
				log === 'all' ? null : cwaInfo.statsTab(log, { page }, { fetch }),
				log === 'all' ? loadAllHistory(fetch) : null
			]);
		} else {
			tabData = await cwaInfo.statsTab(view, range, { fetch });
		}
	} catch (e) {
		tabError = e instanceof Error ? e.message : String(e);
	}
	return { summary, status, ledger, tab, view, log, range, tabData, history, allHistory, tabError, checkedAt: Date.now() };
};
