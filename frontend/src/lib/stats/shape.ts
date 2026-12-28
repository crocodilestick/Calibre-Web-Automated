/**
 * Pure helpers that turn /api/v1/cwa/stats* answers into what the stats page draws.
 * The API returns most datasets as SQL rows (arrays); everything here tolerates missing
 * or malformed values, so a dataset an older server does not send just draws empty.
 */
import { locale } from '$lib/i18n';

export type Row = unknown[];

export const num = (v: unknown): number => {
	const n = typeof v === 'number' ? v : Number(v);
	return Number.isFinite(n) ? n : 0;
};
export const str = (v: unknown): string => (v == null ? '' : String(v));
export const rows = (v: unknown): Row[] => (Array.isArray(v) ? v.filter(Array.isArray) : []);
export const sum = (a: number[]) => a.reduce((s, x) => s + x, 0);
export const max = (a: number[]) => a.reduce((m, x) => (x > m ? x : m), 0);

/* ---------- days ---------- */

const DAY = 86_400_000;
export const isoDay = (d: Date) => d.toISOString().slice(0, 10);
export const addDays = (day: string, n: number) => isoDay(new Date(Date.parse(day + 'T00:00:00Z') + n * DAY));
export const todayUtc = () => isoDay(new Date());

/** Every day from start to end inclusive (YYYY-MM-DD, UTC); empty if end is before start. */
export function dayList(start: string, end: string, cap = 3660): string[] {
	const out: string[] = [];
	let t = Date.parse(start + 'T00:00:00Z');
	const e = Date.parse(end + 'T00:00:00Z');
	if (!Number.isFinite(t) || !Number.isFinite(e)) return out;
	while (t <= e && out.length < cap) {
		out.push(isoDay(new Date(t)));
		t += DAY;
	}
	return out;
}

export type Range = { days?: number | 'all'; start_date?: string; end_date?: string; user_id?: number };

/** The days a range covers, as the page draws them: N days ending today, the custom dates,
 * or (all time) from the first day with data. */
export function rangeDays(range: Range, today: string, firstDataDay?: string): string[] {
	if (range.start_date && range.end_date) return dayList(range.start_date, range.end_date);
	const start =
		range.days === 'all' || range.days == null
			? firstDataDay || addDays(today, -29)
			: addDays(today, -(Math.max(1, num(range.days)) - 1));
	return dayList(start, today);
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const DOW_MON = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
/** "9 Dec" */
export function shortDate(day: string): string {
	const [, m, d] = day.split('-').map(Number);
	return m ? `${d} ${MONTHS[m - 1]}` : day;
}
/** "Wednesday 9 Dec" */
export function longDate(day: string): string {
	const t = Date.parse(day + 'T00:00:00Z');
	return Number.isFinite(t) ? `${DOW_MON[(new Date(t).getUTCDay() + 6) % 7]} ${shortDate(day)}` : day;
}
/** Monday-first weekday index (0 = Monday) of a day. */
export const weekdayMon = (day: string) => (new Date(Date.parse(day + 'T00:00:00Z')).getUTCDay() + 6) % 7;

/** How the page names the period before a range, for "up 24% on last month". */
export function previousPeriodName(range: Range): string {
	if (range.start_date && range.end_date) return 'the period before';
	const d = num(range.days);
	if (d === 7) return 'last week';
	if (d === 30) return 'last month';
	if (d === 365) return 'last year';
	return `the ${d} days before`;
}
/** "this month", "these 90 days", "all time" */
export function periodName(range: Range): string {
	if (range.start_date && range.end_date) return 'in this range';
	if (range.days === 'all') return 'all time';
	const d = num(range.days);
	if (d === 7) return 'this week';
	if (d === 30) return 'this month';
	if (d === 365) return 'this year';
	return `in ${d} days`;
}

/* ---------- activity ---------- */

/** dashboard.timeline rows [day, event_type, count] as one aligned series per event type. */
export function seriesByEvent(timeline: unknown, days: string[]): Record<string, number[]> {
	const at = new Map(days.map((d, i) => [d, i]));
	const out: Record<string, number[]> = {};
	for (const [day, ev, count] of rows(timeline)) {
		const i = at.get(str(day));
		if (i === undefined) continue;
		(out[str(ev)] ??= days.map(() => 0))[i] += num(count);
	}
	return out;
}

/** First day in timeline rows, for all-time ranges. */
export function firstDay(list: unknown, col = 0): string | undefined {
	let first: string | undefined;
	for (const r of rows(list)) {
		const d = str(r[col]).slice(0, 10);
		if (/^\d{4}-\d\d-\d\d$/.test(d) && (!first || d < first)) first = d;
	}
	return first;
}

/** Per-day totals over the given event types. */
export function dailyTotals(series: Record<string, number[]>, keys: readonly string[], n: number): number[] {
	const out = Array<number>(n).fill(0);
	for (const k of keys) series[k]?.forEach((v, i) => (out[i] += v));
	return out;
}

/** [day_of_week (0 = Sunday, as SQLite's %w), hour, count] rows as a Monday-first 7×24 grid. */
export function heatGrid(list: unknown): number[][] {
	const grid = Array.from({ length: 7 }, () => Array<number>(24).fill(0));
	for (const [w, h, c] of rows(list)) {
		const d = (num(w) + 6) % 7;
		const hr = num(h);
		if (d >= 0 && d < 7 && hr >= 0 && hr < 24) grid[d][hr] += num(c);
	}
	return grid;
}

export const hourTotals = (grid: number[][]) => Array.from({ length: 24 }, (_, h) => sum(grid.map((r) => r[h] ?? 0)));

export function peakCell(grid: number[][]): { dow: number; hour: number; value: number } {
	let best = { dow: 0, hour: 0, value: 0 };
	grid.forEach((r, dow) => r.forEach((value, hour) => value > best.value && (best = { dow, hour, value })));
	return best;
}

/** "9 pm", "noon", "midnight"; "21:00" in the other languages. */
export function clockHour(h: number): string {
	if (!locale.startsWith('en')) return `${String(h).padStart(2, '0')}:00`;
	if (h === 0) return 'midnight';
	if (h === 12) return 'noon';
	return h < 12 ? `${h} am` : `${h - 12} pm`;
}
/** "Wednesday nights around 9 pm", or '' when the grid is empty. */
export function busiestPhrase(grid: number[][]): string {
	const p = peakCell(grid);
	if (!p.value) return '';
	const day = DOW_MON[p.dow];
	const at = clockHour(p.hour);
	if (p.hour >= 5 && p.hour < 12) return `${day} mornings around ${at}`;
	if (p.hour >= 12 && p.hour < 17) return `${day} afternoons around ${at}`;
	if (p.hour >= 17 && p.hour < 21) return `${day} evenings around ${at}`;
	return `${day} nights around ${at}`;
}

export type EventChange = { event_type: string; current: number; previous: number; change: number; change_pct: number | null };

/** event_changes.events keyed by type; {} when the server does not send it. */
export function eventChanges(v: unknown): Record<string, EventChange> {
	const events = (v as { events?: unknown })?.events;
	const out: Record<string, EventChange> = {};
	if (!Array.isArray(events)) return out;
	for (const e of events) {
		if (!e || typeof e !== 'object') continue;
		const o = e as Record<string, unknown>;
		const current = num(o.current);
		const previous = num(o.previous);
		out[str(o.event_type)] = {
			event_type: str(o.event_type),
			current,
			previous,
			change: current - previous,
			change_pct: o.change_pct == null ? pctChange(current, previous) : num(o.change_pct)
		};
	}
	return out;
}

export function pctChange(current: number, previous: number): number | null {
	return previous ? ((current - previous) / previous) * 100 : null;
}

/** "+24%", "−3%", "+5" (no base to compare with), or '' when nothing changed. */
export function changeLabel(c: { change: number; change_pct: number | null } | undefined): string {
	if (!c) return '';
	if (c.change_pct == null) return c.change ? `+${c.change} new` : '';
	const r = Math.round(c.change_pct);
	if (!r) return '±0%';
	return r > 0 ? `+${r}%` : `−${-r}%`;
}

/* ---------- parts of a whole ---------- */

/** 100 waffle cells by largest remainder, so the squares always add up to 100. */
export function waffleCells<T extends { value: number }>(items: T[], n = 100): T[] {
	const total = sum(items.map((i) => Math.max(0, i.value)));
	if (!total) return [];
	const exact = items.map((it) => (Math.max(0, it.value) / total) * n);
	const counts = exact.map(Math.floor);
	let left = n - sum(counts);
	exact
		.map((x, i) => [x - Math.floor(x), i] as const)
		.sort((a, b) => b[0] - a[0])
		.forEach(([, i]) => left-- > 0 && counts[i]++);
	return items.flatMap((it, i) => Array<T>(counts[i]).fill(it));
}

/** Whole-percent shares that add up to 100. */
export function percents(values: number[]): number[] {
	const cells = waffleCells(values.map((value, i) => ({ value, i })));
	return values.map((_, i) => cells.filter((c) => c.i === i).length);
}

/** "half", "a third", "most", "62%" */
export function shareWord(frac: number): string {
	if (frac >= 0.45 && frac <= 0.55) return 'half';
	if (frac >= 0.3 && frac <= 0.36) return 'a third';
	if (frac >= 0.23 && frac <= 0.27) return 'a quarter';
	if (frac >= 0.64 && frac <= 0.69) return 'two thirds';
	if (frac >= 0.85) return 'nearly all';
	return `${Math.round(frac * 100)}%`;
}

/* ---------- library ---------- */

/** Total books at the end of each day, given today's total and daily arrivals. */
export function cumulative(total: number, added: number[]): number[] {
	let run = total - sum(added);
	return added.map((a) => (run += a));
}

/** library_growth [day, added] rows aligned with days. */
export function alignDaily(list: unknown, days: string[]): number[] {
	const at = new Map(days.map((d, i) => [d, i]));
	const out = days.map(() => 0);
	for (const [d, c] of rows(list)) {
		const i = at.get(str(d).slice(0, 10));
		if (i !== undefined) out[i] += num(c);
	}
	return out;
}

/** Publication years: peak, and the share published in the last eleven years
 * (or, when none were, the median year), for the "65% published since 2015" line. */
export function pubYearSummary(list: unknown, thisYear: number) {
	const yrs = rows(list)
		.map(([y, c]) => [num(y), num(c)] as const)
		.filter(([y, c]) => y > 0 && c > 0)
		.sort((a, b) => a[0] - b[0]);
	const total = sum(yrs.map(([, c]) => c));
	if (!total) return null;
	const peak = yrs.reduce((a, b) => (b[1] > a[1] ? b : a));
	const since = thisYear - 11;
	const recent = sum(yrs.filter(([y]) => y >= since).map(([, c]) => c));
	let acc = 0;
	const median = yrs.find(([, c]) => (acc += c) >= total / 2)![0];
	const lead =
		recent / total >= 0.05
			? `${Math.round((recent / total) * 100)}% published since ${since}`
			: `half published before ${median}`;
	return { years: yrs, total, peakYear: peak[0], peakCount: peak[1], text: `${lead}; peak ${peak[0]} with ${peak[1]} book${peak[1] === 1 ? '' : 's'}. One dot per book.` };
}

/** Era colour slot for a publication year (heather, lapis, verdigris, brass). */
export function eraOf(year: number): 0 | 1 | 2 | 3 {
	return year >= 2020 ? 3 : year >= 2000 ? 2 : year >= 1980 ? 1 : 0;
}

/** most_fixed_books' "1, 4, 4" (fixes per fixer run) as numbers. */
export const parseRuns = (v: unknown): number[] =>
	str(v)
		.split(',')
		.map((s) => num(s.trim()))
		.filter((n) => n > 0);

/** "The Gods of Mars.epub" → "The Gods of Mars" */
export const bookName = (filename: unknown) => str(filename).replace(/\.(k?epub|mobi|azw3?|pdf|cbz|cbr|txt|rtf|html?)$/i, '');

/** Author from a Calibre library path ("Author/Title (7)/file.epub"). Books fixed while they are
 * imported were still in a temporary folder, which names no author. */
export const authorFromPath = (path: unknown) => {
	const parts = str(path).split('/');
	return parts.length >= 3 && /\(\d+\)$/.test(parts[parts.length - 2]) ? parts[parts.length - 3] : '';
};

/* ---------- session lengths ---------- */

export const SESSION_BINS = [0, 10, 20, 30, 45, 60, 90, 120];

/** session_duration.distribution [minutes, count] rows into fixed bins (120 = 120 and over). */
export function sessionBins(list: unknown, bins = SESSION_BINS): number[] {
	const out = bins.map(() => 0);
	for (const [m, c] of rows(list)) {
		let i = bins.length - 1;
		while (i > 0 && num(m) < bins[i]) i--;
		out[i] += num(c);
	}
	return out;
}

/* ---------- long ranges ---------- */

/** Buckets days into weeks (Monday start) once a range is too long for a cell per day. */
export function bucketDays(days: string[], counts: number[], maxCells = 92): { label: string; value: number; day: string }[] {
	if (days.length <= maxCells)
		return days.map((d, i) => ({ day: d, label: shortDate(d), value: counts[i] ?? 0 }));
	const out: { label: string; value: number; day: string }[] = [];
	days.forEach((d, i) => {
		if (!out.length || weekdayMon(d) === 0) out.push({ day: d, label: `week of ${shortDate(d)}`, value: 0 });
		out[out.length - 1].value += counts[i] ?? 0;
	});
	return out;
}

/* ---------- API ---------- */

export type ClientHours = { client: string; total: number; counts: number[] };

/** client_hourly.clients, or [] when the server does not send it. */
export function clientHours(v: unknown): ClientHours[] {
	const clients = (v as { clients?: unknown })?.clients;
	if (!Array.isArray(clients)) return [];
	return clients
		.filter((c) => c && typeof c === 'object')
		.map((c) => {
			const o = c as Record<string, unknown>;
			const counts = Array.isArray(o.counts) ? o.counts.map(num) : [];
			return { client: str(o.client), total: num(o.total) || sum(counts), counts: Array.from({ length: 24 }, (_, h) => counts[h] ?? 0) };
		})
		.filter((c) => c.total > 0);
}

const CLIENT_SUBJECT: Record<string, string> = {
	'Kobo Sync': 'Kobo devices',
	'Web UI': 'The web app',
	'OPDS Feed': 'OPDS readers',
	'Email Delivery': 'E-mail delivery'
};

/** API headline parts: who makes most requests and when. */
export function apiHeadline(usage: [string, number][], hours: ClientHours[], grid: number[][]) {
	const total = sum(usage.map(([, n]) => n));
	if (!total) return null;
	const [top, n] = usage.reduce((a, b) => (b[1] > a[1] ? b : a));
	const subject = CLIENT_SUBJECT[top] ?? top;
	const own = hours.find((h) => h.client === top)?.counts ?? hourTotals(grid);
	const ownTotal = sum(own);
	const night = sum(own.slice(0, 6));
	let tail = '';
	if (ownTotal && night / ownTotal > 0.5) tail = 'mostly while everyone sleeps';
	else if (ownTotal) tail = `busiest around ${clockHour(own.indexOf(max(own)))}`;
	return { subject, share: shareWord(n / total), tail };
}

/* ---------- machinery ---------- */

export type ServiceDaily = { service: string; label: string; total: number; counts: number[] };

/** service_daily from the system tab, or null when the server does not send it. */
export function serviceDaily(v: unknown): { days: string[]; services: ServiceDaily[] } | null {
	const o = v as { days?: unknown; services?: unknown } | null;
	if (!o || !Array.isArray(o.days) || !Array.isArray(o.services)) return null;
	const days = o.days.map(str);
	return {
		days,
		services: o.services
			.filter((s) => s && typeof s === 'object')
			.map((s) => {
				const r = s as Record<string, unknown>;
				const counts = Array.isArray(r.counts) ? r.counts.map(num) : [];
				return { service: str(r.service), label: str(r.label), total: num(r.total) || sum(counts), counts: days.map((_, i) => counts[i] ?? 0) };
			})
	};
}
