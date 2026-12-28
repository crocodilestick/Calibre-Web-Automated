import { describe, expect, it } from 'vitest';
import { calendar, duration, favourite, goalLine, weekLine } from './shape';

describe('My reading', () => {
	it('writes durations', () => {
		expect([0, 20, 45 * 60, 3600, 12000, 128 * 3600 + 900].map(duration)).toEqual([
			'0 min',
			'< 1 min',
			'45 min',
			'1 h',
			'3 h 20 min',
			'128 h'
		]);
	});

	it('lays the year out in weeks from Monday', () => {
		// 26 December 2025 is a Friday.
		const { weeks, months } = calendar({
			from: '2025-12-26',
			today: '2026-12-25',
			days: { '2025-12-26': 60, '2025-12-27': 0, '2025-12-28': 3600 }
		});
		expect(weeks[0].slice(0, 4)).toEqual([null, null, null, null]);
		expect(weeks[0][4]).toMatchObject({ iso: '2025-12-26', level: 4 });
		expect(weeks[0][5]).toMatchObject({ seconds: 0, level: 1 });
		expect(weeks[1][0]).toMatchObject({ seconds: null, level: 0 });
		expect(weeks.flat().filter(Boolean)).toHaveLength(365);
		expect(months).toHaveLength(12);
	});

	it('finds the favourite day and hour', () => {
		const clock = Array.from({ length: 7 }, () => Array(24).fill(0));
		expect(favourite(clock)).toBeNull();
		clock[6][21] = 100;
		clock[1][8] = 60;
		expect(favourite(clock)).toEqual({ day: 6, hour: 21 });
	});

	it('says how the week and the goal stand', () => {
		const w = (seconds: number, before: number) => weekLine({ days: [], seconds, before });
		expect(w(7200, 3600)).toBe('1 h more than last week by this day.');
		expect(w(0, 0)).toBe('No reading yet this week.');
		expect(w(3600, 3500)).toMatch(/same/);
		const g = (books: number, finished: number, year_share: number) =>
			goalLine({ year: 2026, books, finished, year_share });
		expect(g(24, 24, 0.9)).toBe('Reached.');
		expect(g(24, 26, 0.9)).toBe('Reached, with 2 books on top.');
		expect(g(24, 10, 0.5)).toBe('2 books behind schedule.');
		expect(g(24, 13, 0.5)).toBe('1 book ahead of schedule.');
		expect(g(24, 12, 0.5)).toBe('On schedule.');
	});
});
