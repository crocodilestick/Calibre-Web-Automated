import { dateLocale } from './i18n';

const dateFormat = new Intl.DateTimeFormat(dateLocale, { year: 'numeric', month: 'short', day: 'numeric' });

export function formatDate(value: string | null | undefined): string {
	if (!value) return '';
	const date = new Date(value);
	return Number.isNaN(date.getTime()) ? value : dateFormat.format(date);
}

export function formatYear(value: string | null | undefined): string {
	if (!value) return '';
	return value.slice(0, 4);
}

export function formatBytes(bytes: number | null | undefined): string {
	if (!bytes || bytes <= 0) return '';
	const units = ['B', 'KB', 'MB', 'GB'];
	let value = bytes;
	let unit = 0;
	// Compare the rounded value so 1023.9 KB shows as 1.0 MB, not 1024 KB.
	while (Math.round(value) >= 1024 && unit < units.length - 1) {
		value /= 1024;
		unit++;
	}
	return `${value < 10 && unit > 0 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}

/** Calibre's 0-10 rating as stars 0-5 (halves allowed). */
export function stars(rating: number | null | undefined): number {
	return rating ? Math.round(rating) / 2 : 0;
}

/** "1", "2.5": Calibre series indexes are floats, but usually whole. */
export function seriesIndex(index: number | null | undefined): string {
	if (index === null || index === undefined) return '';
	return Number.isInteger(index) ? String(index) : String(Number(index.toFixed(2)));
}

export function joinNames(names: string[], max = 3): string {
	if (names.length <= max) return names.join(', ');
	return `${names.slice(0, max).join(', ')} +${names.length - max}`;
}
