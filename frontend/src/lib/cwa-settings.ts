/**
 * What the CWA settings page needs to know about each setting: the classic page's
 * wording, ranges and choices, and the rules it applied between fields.
 * Pure functions only, so the page logic can be unit tested.
 */
import { inSentence } from './i18n';

export type Choice = { value: string; label: string; hint?: string };
export type ChoiceGroup = { label: string; options: Choice[] };

/** Run schedules for Hardcover auto-fetch and archived cleanup (classic optgroups). */
export const SCHEDULE_GROUPS: ChoiceGroup[] = [
	{
		label: 'Frequent intervals',
		options: [
			{ value: '15min', label: 'Every 15 minutes' },
			{ value: '30min', label: 'Every 30 minutes' },
			{ value: '1hour', label: 'Every hour' },
			{ value: '2hours', label: 'Every 2 hours' },
			{ value: '4hours', label: 'Every 4 hours' },
			{ value: '6hours', label: 'Every 6 hours' },
			{ value: '12hours', label: 'Every 12 hours' }
		]
	},
	{
		label: 'Daily, weekly or monthly',
		options: [
			{ value: 'daily', label: 'Daily at a set time' },
			{ value: 'weekly', label: 'Weekly on a set day' },
			{ value: 'monthly', label: 'Monthly on a set day' }
		]
	}
];

export const WEEKDAYS: Choice[] = [
	{ value: 'monday', label: 'Monday' },
	{ value: 'tuesday', label: 'Tuesday' },
	{ value: 'wednesday', label: 'Wednesday' },
	{ value: 'thursday', label: 'Thursday' },
	{ value: 'friday', label: 'Friday' },
	{ value: 'saturday', label: 'Saturday' },
	{ value: 'sunday', label: 'Sunday' }
];

export const HOURS: Choice[] = Array.from({ length: 24 }, (_, h) => ({
	value: String(h),
	label: `${String(h).padStart(2, '0')}:00`
}));

/** Which extra fields a schedule type needs: a weekday, a day of the month, a time of day. */
export function scheduleNeeds(schedule: string): { weekday: boolean; monthday: boolean; hour: boolean } {
	return {
		weekday: schedule === 'weekly',
		monthday: schedule === 'monthly',
		hour: schedule === 'daily' || schedule === 'weekly' || schedule === 'monthly'
	};
}

/**
 * The stored day for a schedule type. One column holds both a weekday (weekly) and a day
 * of the month (monthly), so switching type swaps in a sensible value for the new type.
 */
export function dayForSchedule(schedule: string, day: string | null | undefined): string {
	const d = String(day ?? '').toLowerCase();
	const isWeekday = WEEKDAYS.some((w) => w.value === d);
	if (schedule === 'monthly') {
		const n = Number.parseInt(d, 10);
		return Number.isFinite(n) && n >= 1 && n <= 28 ? String(n) : '1';
	}
	return isWeekday ? d : 'sunday';
}

/** Plain-language summary of a schedule, for the line under the controls. */
export function describeSchedule(schedule: string, day: string, hour: number, tz: string): string {
	const time = HOURS[hour]?.label ?? '00:00';
	const zone = tz ? ` (${tz})` : '';
	const interval = SCHEDULE_GROUPS[0].options.find((o) => o.value === schedule);
	if (interval) return `Runs ${inSentence(interval.label)}.`;
	if (schedule === 'daily') return `Runs every day at ${time}${zone}.`;
	if (schedule === 'weekly') {
		const name = WEEKDAYS.find((w) => w.value === day)?.label ?? 'Sunday';
		return `Runs every ${name} at ${time}${zone}.`;
	}
	if (schedule === 'monthly') return `Runs on day ${day} of each month at ${time}${zone}.`;
	return '';
}

export const AUTOMERGE: Choice[] = [
	{ value: 'new_record', label: 'Keep both copies', hint: 'Creates a duplicate record, keeping both copies (default)' },
	{ value: 'overwrite', label: 'Replace the library copy', hint: 'Overwrites the library copy with the newly imported file' },
	{ value: 'ignore', label: 'Keep the library copy', hint: 'Discards the duplicate import, keeps the library copy' }
];

export const SCAN_FREQUENCIES: Choice[] = [
	{ value: 'after_import', label: 'Run after each import (debounced)' },
	{ value: 'manual', label: 'Manual only' }
];

export const RESOLVE_STRATEGIES: Choice[] = [
	{ value: 'newest', label: 'Keep newest', hint: 'Delete older copies, keep the most recently added book' },
	{ value: 'oldest', label: 'Keep oldest', hint: 'Delete newer copies, keep the earliest added' },
	{ value: 'merge', label: 'Merge formats', hint: 'Merge formats into the newest book, delete the rest' },
	{
		value: 'highest_quality_format',
		label: 'Keep highest quality format',
		hint: 'Prefer formats by the format priority ranking below'
	},
	{ value: 'most_metadata', label: 'Keep most metadata', hint: 'Keep the book with the most complete information' },
	{ value: 'largest_file_size', label: 'Keep largest file size', hint: 'Keep the book with the largest total file size' }
];

/** Fields the automatic metadata fetch may overwrite (classic "Metadata Fields to Update"). */
export const METADATA_FIELDS: { key: string; label: string }[] = [
	{ key: 'auto_metadata_update_title', label: 'Title' },
	{ key: 'auto_metadata_update_authors', label: 'Authors' },
	{ key: 'auto_metadata_update_description', label: 'Description' },
	{ key: 'auto_metadata_update_publisher', label: 'Publisher' },
	{ key: 'auto_metadata_update_tags', label: 'Tags and genres' },
	{ key: 'auto_metadata_update_series', label: 'Series' },
	{ key: 'auto_metadata_update_rating', label: 'Rating' },
	{ key: 'auto_metadata_update_published_date', label: 'Published date' },
	{ key: 'auto_metadata_update_identifiers', label: 'Identifiers (ISBN etc.)' },
	{ key: 'auto_metadata_update_cover', label: 'Cover image' }
];

export const DUPLICATE_CRITERIA: { key: string; label: string; hint: string }[] = [
	{ key: 'duplicate_detection_title', label: 'Title', hint: 'Consider book titles' },
	{ key: 'duplicate_detection_author', label: 'Author', hint: 'Consider book authors' },
	{ key: 'duplicate_detection_language', label: 'Language', hint: 'Consider book language' },
	{ key: 'duplicate_detection_series', label: 'Series', hint: 'Consider book series' },
	{ key: 'duplicate_detection_publisher', label: 'Publisher', hint: 'Consider book publisher' },
	{ key: 'duplicate_detection_format', label: 'Format', hint: 'Consider file format' }
];

export type NumberSpec = { min: number; max: number; step: number; default: number; unit?: string };

/** Ranges the server clamps to (cps/cwa_functions.py), shown and enforced in the inputs. */
export const NUMBERS: Record<string, NumberSpec> = {
	ingest_timeout_minutes: { min: 5, max: 120, step: 1, default: 15, unit: 'minutes' },
	ingest_stale_temp_minutes: { min: 0, max: 10080, step: 1, default: 120, unit: 'minutes' },
	ingest_stale_temp_interval: { min: 0, max: 86400, step: 1, default: 600, unit: 'seconds' },
	auto_send_delay_minutes: { min: 1, max: 60, step: 1, default: 5, unit: 'minutes' },
	backup_keep_days: { min: 0, max: 3650, step: 1, default: 0, unit: 'days' },
	cover_download_max_mb: { min: 1, max: 200, step: 1, default: 15, unit: 'MB' },
	hardcover_auto_fetch_min_confidence: { min: 0.5, max: 1, step: 0.01, default: 0.85 },
	duplicate_scan_debounce_seconds: { min: 5, max: 600, step: 1, default: 60, unit: 'seconds' },
	duplicate_auto_resolve_cooldown_minutes: { min: 0, max: 1440, step: 1, default: 0, unit: 'minutes' }
};

/** Error text for a number outside its range, or '' when it's fine. */
export function numberError(key: string, value: unknown): string {
	const spec = NUMBERS[key];
	if (!spec) return '';
	if (typeof value !== 'number' || Number.isNaN(value)) return 'Enter a number';
	if (value < spec.min || value > spec.max) return `Must be between ${spec.min} and ${spec.max}`;
	return '';
}

/** Every number that is out of range, keyed by setting. */
export function numberErrors(values: Record<string, unknown>): Record<string, string> {
	const out: Record<string, string> = {};
	for (const key of Object.keys(NUMBERS)) {
		if (!(key in values)) continue;
		const err = numberError(key, values[key]);
		if (err) out[key] = err;
	}
	return out;
}

/** Common cron schedules for duplicate scans. */
export const CRON_PRESETS: Choice[] = [
	{ value: '', label: 'Off' },
	{ value: '0 3 * * *', label: 'Daily 03:00' },
	{ value: '0 3 * * 0', label: 'Sundays 03:00' },
	{ value: '0 */6 * * *', label: 'Every 6 hours' },
	{ value: '0 3 1 * *', label: 'Monthly, 1st' }
];

/** Quick shape check of a 5-field crontab; the server does the full parse. */
export function cronError(expr: string): string {
	const t = expr.trim();
	if (!t) return '';
	const parts = t.split(/\s+/);
	if (parts.length !== 5) return 'A cron expression has 5 fields: minute hour day month weekday';
	if (!parts.every((p) => /^[\d*/,\-a-zA-Z?]+$/.test(p))) return 'Only digits, names and * / , - are allowed';
	return '';
}

/** Cross-field format rules the classic page enforced (and the server re-applies on save). */
export function formatLocks(target: string, ingestIgnored: string[]) {
	return {
		/** The target format can't be ignored by ingest or conversion. */
		ignoreLocked: (fmt: string) => fmt === target,
		/** The target format is always retained; an ingest-ignored format can't be. */
		retainLocked: (fmt: string) => fmt === target || ingestIgnored.includes(fmt),
		retained: (fmt: string, retainedList: string[]) =>
			fmt === target || (retainedList.includes(fmt) && !ingestIgnored.includes(fmt))
	};
}

export type Provider = {
	id: string;
	name: string;
	community?: boolean;
	configurable?: boolean;
	/** 'missing': a required setting is empty; 'recommended': a suggested one is. */
	setup?: 'missing' | 'recommended' | null;
};

/** Providers in hierarchy order, followed by any the saved hierarchy doesn't name yet. */
export function orderProviders(hierarchy: unknown, providers: Provider[]): Provider[] {
	const byId = new Map(providers.map((p) => [p.id, p]));
	const out: Provider[] = [];
	for (const id of Array.isArray(hierarchy) ? hierarchy : []) {
		const p = byId.get(String(id));
		if (p) {
			out.push(p);
			byId.delete(p.id);
		}
	}
	return [...out, ...byId.values()];
}

/** The global on/off map with every provider present; unknown providers default to on. */
export function enabledMap(map: unknown, providers: Provider[]): Record<string, boolean> {
	const src = map && typeof map === 'object' && !Array.isArray(map) ? (map as Record<string, unknown>) : {};
	return Object.fromEntries(providers.map((p) => [p.id, p.id in src ? Boolean(src[p.id]) : true]));
}

/** Formats in priority order, highest first (ties keep name order). */
export function priorityOrder(priority: unknown): string[] {
	const src = priority && typeof priority === 'object' && !Array.isArray(priority) ? (priority as Record<string, number>) : {};
	return Object.keys(src).sort((a, b) => Number(src[b]) - Number(src[a]) || a.localeCompare(b));
}

/**
 * Priorities for formats in ranked order. Same formula as the classic page:
 * top gets 100, each step down loses floor(100 / count).
 */
export function rankPriorities(order: string[]): Record<string, number> {
	const step = order.length ? Math.floor(100 / order.length) : 0;
	return Object.fromEntries(order.map((fmt, i) => [fmt, 100 - i * step]));
}

/** Settings that exist in the database but that the classic page never showed. */
export const HIDDEN_SETTINGS = new Set([
	'default_settings', // internal marker
	'duplicate_detection_use_sql', // the duplicate index replaced both ways of scanning
	'duplicate_scan_method',
	'duplicate_scan_hour', // not used by any scheduler; cron replaces it
	'duplicate_scan_chunk_size' // not read by the scanner
]);

/** A site with a store per country, each added store a provider of its own. */
export interface StoreSite {
	/** CWA setting with the added stores, separated by spaces */
	setting: string;
	name: string;
	/** start of the provider ids ("amazon" -> "amazon_co_uk") */
	id: string;
	/** every store it has, with the label to pick it by */
	stores: Record<string, string>;
	providerName: (store: string) => string;
	hint: string;
}

const AMAZON_DOMAINS = ['com', 'co.uk', 'ca', 'com.au', 'in', 'de', 'fr', 'it', 'es', 'nl', 'com.br', 'com.mx'];
const KOBO_STORES: Record<string, string> = {
	us: 'United States', gb: 'United Kingdom', ie: 'Ireland', ca: 'Canada', 'ca-fr': 'Canada (French)', au: 'Australia', nz: 'New Zealand',
	de: 'Germany', at: 'Austria', fr: 'France', be: 'Belgium (Dutch)', 'be-fr': 'Belgium (French)', nl: 'Netherlands', it: 'Italy',
	es: 'Spain', mx: 'Mexico', pt: 'Portugal', br: 'Brazil', jp: 'Japan', tw: 'Taiwan', tr: 'Turkey'
};

/** The same stores as AMAZON_DOMAINS and KOBO_STORES in cps/metadata_provider/. */
export const STORE_SITES: StoreSite[] = [
	{
		setting: 'metadata_amazon_stores', name: 'Amazon', id: 'amazon',
		stores: Object.fromEntries(AMAZON_DOMAINS.map((d) => [d, `amazon.${d}`])),
		providerName: (d) => `Amazon.${d}`,
		hint: 'Each store is a provider of its own, ordered and switched like the others. For Japan, install AmazonJp from Community providers below.'
	},
	{
		setting: 'metadata_kobo_stores', name: 'Kobo', id: 'kobo',
		stores: KOBO_STORES,
		providerName: (c) => `Kobo ${KOBO_STORES[c]}`,
		hint: "The Kobo provider picks a store by the book's language. Add a store to search it every time, as a provider of its own."
	}
];

/** Provider id of an added store ("co.uk" -> "amazon_co_uk"). */
export const storeProviderId = (site: StoreSite, store: string) => `${site.id}_${store.replace(/[.-]/g, '_')}`;

/** The space-separated stores setting as a clean list. */
export function addedStores(site: StoreSite, value: unknown): string[] {
	const out: string[] = [];
	for (const s of String(value ?? '').split(/[\s,]+/)) if (Object.hasOwn(site.stores, s) && !out.includes(s)) out.push(s);
	return out;
}

/**
 * The provider list as it will be once the site's stores are saved: store providers the
 * server knows but that were removed drop out, added ones show up straight away.
 */
export function withStores(providers: Provider[], site: StoreSite, stores: string[]): Provider[] {
	const storeIds = new Map(Object.keys(site.stores).map((s) => [storeProviderId(site, s), s]));
	const kept = providers.filter((p) => p.community || !storeIds.has(p.id) || stores.includes(storeIds.get(p.id)!));
	const have = new Set(kept.map((p) => p.id));
	const added = stores.filter((s) => !have.has(storeProviderId(site, s))).map((s) => ({ id: storeProviderId(site, s), name: site.providerName(s) }) as Provider);
	return [...kept, ...added];
}
