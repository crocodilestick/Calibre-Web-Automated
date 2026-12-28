// Pure helpers for the recap page and its share image.
import { plural } from '$lib/i18n';
import type { Recap, RecapBook } from '$api';

export const MONTHS = [
	'January',
	'February',
	'March',
	'April',
	'May',
	'June',
	'July',
	'August',
	'September',
	'October',
	'November',
	'December'
];
export const MONTHS_SHORT = MONTHS.map((m) => m.slice(0, 3));
export const WEEKDAYS = ['Mondays', 'Tuesdays', 'Wednesdays', 'Thursdays', 'Fridays', 'Saturdays', 'Sundays'];

/** "3 March" from YYYY-MM-DD, with no time zone shifts. */
export function dayLabel(iso: string | null): string {
	if (!iso) return '';
	const [, m, d] = iso.split('-').map(Number);
	return `${d} ${MONTHS[m - 1]}`;
}

/** "3 to 8 March", "28 February to 3 March". */
export function rangeLabel(from: string | null, to: string | null): string {
	if (!from || !to) return '';
	if (from === to) return dayLabel(from);
	const [, fm, fd] = from.split('-').map(Number);
	const [, tm] = to.split('-').map(Number);
	return fm === tm ? `${fd} to ${dayLabel(to)}` : `${dayLabel(from)} to ${dayLabel(to)}`;
}

export { plural };

export interface DayCell {
	iso: string;
	count: number;
	/** 0 (nothing) to 4 (busiest). */
	level: number;
	month: number;
}

/**
 * The year as weeks of seven days, Monday first, for the calendar heatmap. Days outside
 * the year are null so the first and last columns line up with real weekdays.
 */
export function calendarWeeks(year: number, calendar: Record<string, number>): (DayCell | null)[][] {
	const max = Math.max(0, ...Object.values(calendar));
	const level = (n: number) => (n <= 0 || max <= 0 ? 0 : Math.min(4, Math.ceil((n / max) * 4)));
	const weeks: (DayCell | null)[][] = [];
	const first = new Date(Date.UTC(year, 0, 1));
	let week: (DayCell | null)[] = Array((first.getUTCDay() + 6) % 7).fill(null);
	for (let t = first.getTime(); new Date(t).getUTCFullYear() === year; t += 86_400_000) {
		const day = new Date(t);
		const iso = day.toISOString().slice(0, 10);
		const count = calendar[iso] ?? 0;
		week.push({ iso, count, level: level(count), month: day.getUTCMonth() });
		if (week.length === 7) {
			weeks.push(week);
			week = [];
		}
	}
	if (week.length) weeks.push([...week, ...Array(7 - week.length).fill(null)]);
	return weeks;
}

/** Index of the first week column that holds each month's first day, for the labels. */
export function monthColumns(weeks: (DayCell | null)[][]): { month: number; column: number }[] {
	const out: { month: number; column: number }[] = [];
	weeks.forEach((week, column) => {
		for (const cell of week) if (cell && cell.iso.endsWith('-01')) out.push({ month: cell.month, column });
	});
	return out;
}

/** Books grouped by finishing month, for the shelf and the monthly stacks. */
export function byMonth(books: RecapBook[]): RecapBook[][] {
	const out: RecapBook[][] = Array.from({ length: 12 }, () => []);
	for (const book of books) out[Number(book.finished.slice(5, 7)) - 1].push(book);
	return out;
}

/** "Hours on your Kobo", rounded so small numbers stay honest. */
export function hoursLabel(minutes: number | null): string | null {
	if (!minutes) return null;
	if (minutes < 90) return plural(minutes, 'minute');
	return plural(Math.round(minutes / 60), 'hour');
}

/** One line under the title. */
export function headline(r: Recap): string {
	const parts = [plural(r.finished.count, 'book')];
	if (r.finished.pages)
		parts.push(
			`${r.finished.pages.toLocaleString()} pages${r.finished.pages_known < r.finished.count ? ' counted' : ''}`
		);
	if (r.authors_count) parts.push(plural(r.authors_count, 'author'));
	return parts.join(', ') + '.';
}
