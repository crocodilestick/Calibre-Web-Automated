// Pure helpers for "My reading".
import { plural } from '$lib/i18n';
import type { ReadingSource, ReadingStats } from '$api';

const DAY = 86_400_000;
const at = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

/** "45 min", "3 h 20 min", "128 h": minutes stop mattering at ten hours. */
export function duration(seconds: number): string {
	const minutes = Math.round(seconds / 60);
	if (seconds > 0 && minutes === 0) return '< 1 min';
	if (minutes < 60) return `${minutes} min`;
	const h = Math.floor(minutes / 60);
	if (h >= 10) return `${Math.round(minutes / 60).toLocaleString()} h`;
	return minutes % 60 ? `${h} h ${minutes % 60} min` : `${h} h`;
}

/** "Thursday, 3 December" in the reader's language, with no time zone shifts. */
export const longDay = (iso: string) =>
	new Date(at(iso)).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long', timeZone: 'UTC' });
export const shortDay = (iso: string) =>
	new Date(at(iso)).toLocaleDateString(undefined, { day: 'numeric', month: 'short', timeZone: 'UTC' });
/** 0 is Monday. */
export const weekday = (i: number, width: 'long' | 'short' | 'narrow' = 'long') =>
	new Date(Date.UTC(2024, 0, 1 + i)).toLocaleDateString(undefined, { weekday: width, timeZone: 'UTC' });
export const monthName = (month: string, width: 'long' | 'short' = 'short') =>
	new Date(at(`${month}-01`)).toLocaleDateString(undefined, { month: width, timeZone: 'UTC' });
export const hourLabel = (h: number) =>
	new Date(Date.UTC(2024, 0, 1, h)).toLocaleTimeString(undefined, {
		hour: 'numeric',
		minute: '2-digit',
		timeZone: 'UTC'
	});

export interface Cell {
	iso: string;
	/** null: no reading that day. 0: reading, but no time known. */
	seconds: number | null;
	/** 0 for nothing, up to 4 for the fullest days. */
	level: number;
}

/** The year up to today in weeks of seven, Monday first, and where each month's label goes. */
export function calendar(stats: Pick<ReadingStats, 'from' | 'today' | 'days'>) {
	const read = Object.values(stats.days)
		.filter((s) => s > 0)
		.sort((a, b) => a - b);
	// Measured against a good day rather than the longest one, or one long flight dims the whole year.
	const good = read.length ? read[Math.floor((read.length - 1) * 0.9)] : 0;
	const level = (s: number | undefined) =>
		s === undefined ? 0 : s <= 0 || !good ? 1 : Math.min(4, Math.max(1, Math.ceil((s / good) * 4)));
	const first = at(stats.from);
	const lead = (new Date(first).getUTCDay() + 6) % 7;
	const cells: (Cell | null)[] = Array(lead).fill(null);
	const months: { month: string; column: number }[] = [];
	for (let t = first; t <= at(stats.today); t += DAY) {
		const iso = new Date(t).toISOString().slice(0, 10);
		if (iso.endsWith('-01')) months.push({ month: iso.slice(0, 7), column: Math.floor(cells.length / 7) });
		cells.push({ iso, seconds: stats.days[iso] ?? null, level: level(stats.days[iso]) });
	}
	while (cells.length % 7) cells.push(null);
	const weeks = Array.from({ length: cells.length / 7 }, (_, w) => cells.slice(w * 7, w * 7 + 7));
	return { weeks, months };
}

/** The weekday with the most reading and the hour with the most, or null without timed reading. */
export function favourite(clock: number[][]): { day: number; hour: number } | null {
	const byDay = clock.map((row) => row.reduce((a, b) => a + b, 0));
	const byHour = Array.from({ length: 24 }, (_, h) => clock.reduce((a, row) => a + row[h], 0));
	if (!byDay.some(Boolean)) return null;
	return { day: byDay.indexOf(Math.max(...byDay)), hour: byHour.indexOf(Math.max(...byHour)) };
}

/** How this week compares, as one sentence. */
export function weekLine(week: ReadingStats['week']): string {
	const diff = week.seconds - week.before;
	if (!week.seconds && !week.before) return 'No reading yet this week.';
	if (!week.before) return 'Last week had nothing by this day.';
	if (Math.abs(diff) < 300) return 'About the same as last week by this day.';
	const by = duration(Math.abs(diff));
	return diff > 0 ? `${by} more than last week by this day.` : `${by} less than last week by this day.`;
}

/** Where the goal stands, as one sentence. */
export function goalLine(goal: ReadingStats['goal']): string {
	if (!goal.books) return '';
	const left = goal.books - goal.finished;
	if (left <= 0) return left ? `Reached, with ${plural(-left, 'book')} on top.` : 'Reached.';
	const ahead = Math.floor(goal.finished - goal.books * goal.year_share);
	if (ahead >= 1) return `${plural(ahead, 'book')} ahead of schedule.`;
	const behind = Math.floor(goal.books * goal.year_share - goal.finished);
	if (behind >= 1) return `${plural(behind, 'book')} behind schedule.`;
	return 'On schedule.';
}

export const SOURCE_NAMES: Record<ReadingSource, string> = {
	web: 'Web reader',
	readest: 'Readest',
	koreader: 'KOReader',
	kobo: 'Kobo'
};
