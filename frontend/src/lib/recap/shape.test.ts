import { describe, expect, it } from 'vitest';
import type { Recap } from '$api';
import { layoutShelves } from './card';
import { byMonth, calendarWeeks, dayLabel, hoursLabel, monthColumns, rangeLabel } from './shape';

const book = (id: number, finished: string, pages: number | null = null) => ({
	id,
	title: `Book ${id}`,
	authors: ['A'],
	series: null,
	series_index: null,
	language: 'eng',
	pages,
	published: null,
	finished,
	cover_url: null,
	cover_srcset: null
});

describe('labels', () => {
	it('reads dates without time zone shifts', () => {
		expect(dayLabel('2026-03-01')).toBe('1 March');
		expect(rangeLabel('2026-03-03', '2026-03-08')).toBe('3 to 8 March');
		expect(rangeLabel('2026-02-28', '2026-03-02')).toBe('28 February to 2 March');
		expect(rangeLabel('2026-02-28', '2026-02-28')).toBe('28 February');
	});
	it('keeps small Kobo times in minutes', () => {
		expect(hoursLabel(null)).toBeNull();
		expect(hoursLabel(45)).toBe('45 minutes');
		expect(hoursLabel(600)).toBe('10 hours');
	});
});

describe('calendarWeeks', () => {
	it('lays the year out Monday first with padding', () => {
		const weeks = calendarWeeks(2026, { '2026-01-01': 2, '2026-06-15': 4 });
		// 1 Jan 2026 is a Thursday: three blank days before it.
		expect(weeks[0].slice(0, 3)).toEqual([null, null, null]);
		expect(weeks[0][3]?.iso).toBe('2026-01-01');
		expect(weeks[0][3]?.level).toBe(2);
		expect(weeks.flat().filter(Boolean)).toHaveLength(365);
		expect(weeks.every((w) => w.length === 7)).toBe(true);
		const june = weeks.flat().find((c) => c?.iso === '2026-06-15');
		expect(june?.level).toBe(4);
		expect(monthColumns(weeks)).toHaveLength(12);
	});
});

describe('byMonth', () => {
	it('groups by finishing month', () => {
		const grouped = byMonth([book(1, '2026-01-02'), book(2, '2026-12-31'), book(3, '2026-01-20')]);
		expect(grouped[0].map((b) => b.id)).toEqual([1, 3]);
		expect(grouped[11].map((b) => b.id)).toEqual([2]);
	});
});

describe('layoutShelves', () => {
	const recapOf = (n: number) =>
		({
			finished: {
				books: Array.from({ length: n }, (_, i) => book(i + 1, '2026-01-01', 300))
			}
		}) as unknown as Recap;
	it('keeps a short year on one shelf at full size', () => {
		const out = layoutShelves(recapOf(5));
		expect(out.rows).toBe(1);
		expect(out.scale).toBeGreaterThan(1);
	});
	it('never uses more than three shelves', () => {
		for (const n of [40, 120, 600]) {
			const out = layoutShelves(recapOf(n));
			expect(out.rows).toBeLessThanOrEqual(3);
			expect(out.placed.every((p) => p.x + p.width <= 920)).toBe(true);
		}
	});
});
