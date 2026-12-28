import { describe, expect, it } from 'vitest';
import {
	HOURS, SCHEDULE_GROUPS, WEEKDAYS, cronError, dayForSchedule, describeSchedule, enabledMap, formatLocks,
	numberError, numberErrors, orderProviders, priorityOrder, rankPriorities, scheduleNeeds, STORE_SITES, addedStores, storeProviderId, withStores
} from './cwa-settings';

const providers = [
	{ id: 'google', name: 'Google Books' },
	{ id: 'ibdb', name: 'IBDb' },
	{ id: 'dnb', name: 'DNB' },
	{ id: 'hardcover', name: 'Hardcover' }
];

describe('schedules', () => {
	it('offers every schedule the server accepts, weekdays and 24 hours', () => {
		const values = SCHEDULE_GROUPS.flatMap((g) => g.options.map((o) => o.value));
		expect(values).toEqual(['15min', '30min', '1hour', '2hours', '4hours', '6hours', '12hours', 'daily', 'weekly', 'monthly']);
		expect(WEEKDAYS.map((d) => d.value)).toHaveLength(7);
		expect(HOURS[0].label).toBe('00:00');
		expect(HOURS[23].label).toBe('23:00');
	});

	it('shows day and hour pickers only where they apply', () => {
		expect(scheduleNeeds('6hours')).toEqual({ weekday: false, monthday: false, hour: false });
		expect(scheduleNeeds('daily')).toEqual({ weekday: false, monthday: false, hour: true });
		expect(scheduleNeeds('weekly')).toEqual({ weekday: true, monthday: false, hour: true });
		expect(scheduleNeeds('monthly')).toEqual({ weekday: false, monthday: true, hour: true });
	});

	it('swaps the shared day column between weekday and day of month', () => {
		expect(dayForSchedule('monthly', 'sunday')).toBe('1');
		expect(dayForSchedule('monthly', '14')).toBe('14');
		expect(dayForSchedule('monthly', '31')).toBe('1');
		expect(dayForSchedule('weekly', '14')).toBe('sunday');
		expect(dayForSchedule('weekly', 'Friday')).toBe('friday');
	});

	it('describes a schedule in words', () => {
		expect(describeSchedule('weekly', 'friday', 2, 'CET')).toBe('Runs every Friday at 02:00 (CET).');
		expect(describeSchedule('monthly', '3', 23, '')).toBe('Runs on day 3 of each month at 23:00.');
		expect(describeSchedule('30min', 'sunday', 0, 'UTC')).toBe('Runs every 30 minutes.');
	});
});

describe('numbers and cron', () => {
	it('enforces the ranges the server clamps to', () => {
		expect(numberError('auto_send_delay_minutes', 0)).toMatch('between 1 and 60');
		expect(numberError('auto_send_delay_minutes', 5)).toBe('');
		expect(numberError('hardcover_auto_fetch_min_confidence', 0.4)).toMatch('between 0.5 and 1');
		expect(numberError('ingest_timeout_minutes', Number.NaN)).toBe('Enter a number');
		expect(numberErrors({ cover_download_max_mb: 500, ingest_timeout_minutes: 15 })).toEqual({
			cover_download_max_mb: 'Must be between 1 and 200'
		});
	});

	it('checks the shape of a cron expression', () => {
		expect(cronError('')).toBe('');
		expect(cronError('0 3 * * *')).toBe('');
		expect(cronError('*/15 1-5 * * mon,fri')).toBe('');
		expect(cronError('0 3 * *')).toMatch('5 fields');
		expect(cronError('0 3 * * ; rm')).not.toBe('');
	});
});

describe('format rules', () => {
	const locks = formatLocks('epub', ['cbz']);
	it('never lets the target format be ignored', () => {
		expect(locks.ignoreLocked('epub')).toBe(true);
		expect(locks.ignoreLocked('pdf')).toBe(false);
	});
	it('always retains the target format and never an ingest-ignored one', () => {
		expect(locks.retained('epub', [])).toBe(true);
		expect(locks.retained('cbz', ['cbz'])).toBe(false);
		expect(locks.retainLocked('cbz')).toBe(true);
		expect(locks.retained('pdf', ['pdf'])).toBe(true);
	});
});

describe('metadata providers', () => {
	it('orders by the saved hierarchy and appends new providers', () => {
		expect(orderProviders(['dnb', 'gone', 'google'], providers).map((p) => p.id)).toEqual(['dnb', 'google', 'ibdb', 'hardcover']);
		expect(orderProviders('not a list', providers).map((p) => p.id)).toEqual(['google', 'ibdb', 'dnb', 'hardcover']);
	});
	it('treats providers missing from the map as on', () => {
		expect(enabledMap({ google: false }, providers)).toEqual({ google: false, ibdb: true, dnb: true, hardcover: true });
		expect(enabledMap(null, providers).dnb).toBe(true);
	});
});

describe('format priority', () => {
	it('sorts highest first with ties by name', () => {
		expect(priorityOrder({ PDF: 60, EPUB: 100, CBZ: 35, CBR: 35 })).toEqual(['EPUB', 'PDF', 'CBR', 'CBZ']);
	});
	it('recomputes scores from rank like the classic page', () => {
		expect(rankPriorities(['EPUB', 'PDF', 'CBZ', 'TXT'])).toEqual({ EPUB: 100, PDF: 75, CBZ: 50, TXT: 25 });
		expect(priorityOrder(rankPriorities(['TXT', 'EPUB', 'PDF']))).toEqual(['TXT', 'EPUB', 'PDF']);
	});
});

describe('stores as providers', () => {
	const [amazon, kobo] = STORE_SITES;
	it('cleans the stored list', () => {
		expect(addedStores(amazon, 'de  co.uk it de nope')).toEqual(['de', 'co.uk', 'it']);
		expect(addedStores(amazon, null)).toEqual([]);
		expect(addedStores(kobo, 'br ca-fr co.uk constructor')).toEqual(['br', 'ca-fr']);
		expect(storeProviderId(amazon, 'com.au')).toBe('amazon_com_au');
		expect(storeProviderId(kobo, 'ca-fr')).toBe('kobo_ca_fr');
	});
	it('shows added stores before saving and drops removed ones', () => {
		const server = [
			{ id: 'amazon_co_uk', name: 'Amazon.co.uk' },
			{ id: 'amazon_de', name: 'Amazon.de' },
			{ id: 'amazon_fr', name: 'Amazon.fr', community: true },
			{ id: 'google', name: 'Google' }
		];
		expect(withStores(server, amazon, ['co.uk', 'it']).map((p) => p.id)).toEqual(['amazon_co_uk', 'amazon_fr', 'google', 'amazon_it']);
		expect(withStores(server, amazon, ['it']).find((p) => p.id === 'amazon_it')?.name).toBe('Amazon.it');
	});
	it('keeps the Kobo provider that picks its own store', () => {
		const server = [{ id: 'kobo', name: 'Kobo' }, { id: 'kobo_de', name: 'Kobo Germany' }];
		expect(withStores(server, kobo, ['br']).map((p) => p.name)).toEqual(['Kobo', 'Kobo Brazil']);
	});
});
