import { describe, expect, it } from 'vitest';
import { COVER_FX, coverFx, fxLayers } from './cover-fx';

describe('coverFx', () => {
	it('defaults to scrying light for missing or unknown values', () => {
		expect(coverFx(undefined)).toBe('scry');
		expect(coverFx('sparkles')).toBe('scry');
	});

	it('keeps every known effect', () => {
		for (const f of COVER_FX) expect(coverFx(f.id)).toBe(f.id);
	});

	it('matches the server list', () => {
		// cps/api/serializers.py COVER_PREVIEW_EFFECTS
		expect(COVER_FX.map((f) => f.id)).toEqual(['scry', 'wane', 'mist', 'mist_wane', 'echo', 'off']);
	});
});

describe('fxLayers', () => {
	it('draws mist and wane together for mist_wane', () => {
		expect(fxLayers('mist_wane')).toEqual({ scry: false, mist: true, wane: true, echo: false });
	});

	it('draws nothing when off', () => {
		expect(Object.values(fxLayers('off')).some(Boolean)).toBe(false);
	});
});
