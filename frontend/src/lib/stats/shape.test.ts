import { describe, expect, it } from 'vitest';
import { describe as describeRow, when } from '$lib/components/stats/history';
import { heat } from './palette';
import { viewOf } from './load';
import {
	alignDaily, apiHeadline, authorFromPath, bookName, bucketDays, busiestPhrase, changeLabel, clientHours, clockHour,
	cumulative, dailyTotals, dayList, eventChanges, firstDay, heatGrid, hourTotals, parseRuns, percents, periodName,
	previousPeriodName, pubYearSummary, rangeDays, serviceDaily, sessionBins, seriesByEvent, shareWord, shortDate, waffleCells
} from './shape';

describe('days', () => {
	it('lists days inclusively and survives bad input', () => {
		expect(dayList('2026-02-27', '2026-03-02')).toEqual(['2026-02-27', '2026-02-28', '2026-03-01', '2026-03-02']);
		expect(dayList('2026-03-02', '2026-03-01')).toEqual([]);
		expect(dayList('nope', '2026-03-01')).toEqual([]);
	});
	it('covers N days ending today, custom dates, or all time from the first data day', () => {
		expect(rangeDays({ days: 7 }, '2026-12-10')).toHaveLength(7);
		expect(rangeDays({ days: 7 }, '2026-12-10')[0]).toBe('2026-12-04');
		expect(rangeDays({ start_date: '2026-01-01', end_date: '2026-01-03' }, '2026-12-10')).toEqual(['2026-01-01', '2026-01-02', '2026-01-03']);
		expect(rangeDays({ days: 'all' }, '2026-12-10', '2026-12-08')).toEqual(['2026-12-08', '2026-12-09', '2026-12-10']);
	});
	it('names periods', () => {
		expect(previousPeriodName({ days: 30 })).toBe('last month');
		expect(previousPeriodName({ days: 90 })).toBe('the 90 days before');
		expect(periodName({ days: 7 })).toBe('this week');
		expect(periodName({ days: 'all' })).toBe('all time');
		expect(shortDate('2026-11-28')).toBe('28 Nov');
	});
});

describe('activity', () => {
	const days = ['2026-12-08', '2026-12-09', '2026-12-10'];
	const timeline = [['2026-12-08', 'READ', 2], ['2026-12-10', 'READ', 5], ['2026-12-10', 'LOGIN', 1], ['2026-11-01', 'READ', 9], 'junk'];
	it('aligns the timeline per event and totals it per day', () => {
		const s = seriesByEvent(timeline, days);
		expect(s.READ).toEqual([2, 0, 5]);
		expect(dailyTotals(s, ['READ', 'LOGIN', 'EMAIL'], 3)).toEqual([2, 0, 6]);
		expect(firstDay(timeline)).toBe('2026-11-01');
	});
	it('turns SQLite weekday rows into a Monday-first grid and finds the busiest hour', () => {
		const grid = heatGrid([[0, 21, 4], [3, 21, 9], [3, 8, 1], [9, 1, 1]]);
		expect(grid[6][21]).toBe(4); // Sunday is last
		expect(grid[2][21]).toBe(9); // Wednesday
		expect(hourTotals(grid)[21]).toBe(13);
		expect(busiestPhrase(grid)).toBe('Wednesday nights around 9 pm');
		expect(busiestPhrase(heatGrid([]))).toBe('');
		expect([clockHour(0), clockHour(12), clockHour(7)]).toEqual(['midnight', 'noon', '7 am']);
	});
	it('reads event changes and labels them', () => {
		const c = eventChanges({ events: [{ event_type: 'READ', current: 124, previous: 100, change: 24, change_pct: 24 }, { event_type: 'EMAIL', current: 3, previous: 0, change: 3, change_pct: null }] });
		expect(changeLabel(c.READ)).toBe('+24%');
		expect(changeLabel(c.EMAIL)).toBe('+3 new');
		expect(changeLabel({ change: -5, change_pct: -12.4 })).toBe('−12%');
		expect(changeLabel(undefined)).toBe('');
		expect(eventChanges(undefined)).toEqual({});
	});
	it('bins session lengths', () => {
		expect(sessionBins([[0, 1], [15, 2], [130, 4], [600, 1]])).toEqual([1, 2, 0, 0, 0, 0, 0, 5]);
	});
});

describe('parts of a whole', () => {
	it('always fills exactly 100 waffle cells', () => {
		const cells = waffleCells([{ value: 1 }, { value: 1 }, { value: 1 }]);
		expect(cells).toHaveLength(100);
		expect(waffleCells([{ value: 0 }])).toEqual([]);
		expect(percents([1, 1, 1]).reduce((a, b) => a + b)).toBe(100);
	});
	it('words shares', () => {
		expect(shareWord(0.5)).toBe('half');
		expect(shareWord(0.33)).toBe('a third');
		expect(shareWord(0.9)).toBe('nearly all');
		expect(shareWord(0.41)).toBe('41%');
	});
});

describe('library', () => {
	it('builds the size line from today\'s total backwards', () => {
		expect(cumulative(10, [1, 0, 2])).toEqual([8, 8, 10]);
		expect(alignDaily([['2026-12-09', 2], ['2026-01-01', 5]], ['2026-12-09', '2026-12-10'])).toEqual([2, 0]);
	});
	it('summarises publication years', () => {
		const s = pubYearSummary([[2020, 3], [2016, 1], [1990, 1]], 2026)!;
		expect(s.text).toBe('80% published since 2015; peak 2020 with 3 books. One dot per book.');
		expect(pubYearSummary([[1850, 1], [1890, 2]], 2026)!.text).toMatch(/^half published before 1890; peak 1890/);
		expect(pubYearSummary([], 2026)).toBeNull();
	});
	it('reads most-fixed rows', () => {
		expect(parseRuns('1, 4, x, 2')).toEqual([1, 4, 2]);
		expect(bookName('Dracula.epub')).toBe('Dracula');
		expect(authorFromPath('Bram Stoker/Dracula (18)/Dracula.epub')).toBe('Bram Stoker');
		expect(authorFromPath('/config/.cwa_conversion_tmp/batch_x/0/fixed/Dracula.epub')).toBe('');
	});
});

describe('api and machinery', () => {
	it('reads client hours and writes the headline', () => {
		const hours = clientHours({ clients: [{ client: 'Kobo Sync', total: 10, counts: [0, 4, 4] }, { client: 'Web UI', total: 0, counts: [] }] });
		expect(hours).toHaveLength(1);
		expect(hours[0].counts).toHaveLength(24);
		expect(apiHeadline([['Kobo Sync', 10], ['Web UI', 10]], hours, heatGrid([]))).toEqual({ subject: 'Kobo devices', share: 'half', tail: 'mostly while everyone sleeps' });
		expect(apiHeadline([], [], heatGrid([]))).toBeNull();
		expect(clientHours(undefined)).toEqual([]);
	});
	it('reads service_daily and buckets long ranges into weeks', () => {
		const d = serviceDaily({ days: ['2026-12-09', '2026-12-10'], services: [{ service: 'imports', label: 'Imports', counts: [1] }] })!;
		expect(d.services[0]).toMatchObject({ total: 1, counts: [1, 0] });
		expect(serviceDaily(null)).toBeNull();
		const days = dayList('2026-01-01', '2026-12-31');
		const weeks = bucketDays(days, days.map(() => 1));
		expect(weeks.length).toBeLessThan(60);
		expect(weeks.reduce((s, w) => s + w.value, 0)).toBe(365);
		expect(bucketDays(['2026-12-10'], [3])).toEqual([{ day: '2026-12-10', label: '10 Dec', value: 3 }]);
	});
	it('describes history rows', () => {
		expect(describeRow('conversions', { filename: 'X.mobi', original_format: 'mobi', end_format: '' })).toEqual({ what: 'X: MOBI → ?', result: 'failed', bad: true });
		expect(describeRow('epub_fixer', { filename: 'Y.epub', num_of_fixes_applied: '1', manually_triggered: 'True' }).result).toBe('1 fix, run by hand');
		expect(describeRow('epub_fixer_fixes', { filename: 'Y.epub', fixes_applied: '["A", "B"]' }).result).toBe('A, B');
		const now = new Date('2026-12-10T12:00:00Z');
		expect(when('2026-12-10 08:05:00', now)).toBe('08:05');
		expect(when('2026-11-02 08:05:00', now)).toBe('2 Nov');
	});
	it('maps tabs to the four views', () => {
		expect(viewOf('activity')).toEqual({ view: 'activity', log: 'all' });
		expect(viewOf('imports')).toEqual({ view: 'machinery', log: 'imports' });
		expect(viewOf('system')).toEqual({ view: 'machinery', log: 'all' });
	});
	it('ramps heat through the theme variables', () => {
		expect(heat(0)).toBe('var(--stat-ground)');
		expect(heat(1)).toContain('100%');
	});
});
