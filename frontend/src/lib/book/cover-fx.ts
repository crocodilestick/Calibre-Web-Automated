// How a cover that is not saved yet (a metadata result's cover, or a picked file) floats on
// the book edit page until it is saved. Saved per user (PATCH /auth/me cover_preview_fx);
// keep in step with COVER_PREVIEW_EFFECTS in cps/api/serializers.py. Styles: cover-fx.css.

export const COVER_FX = [
	{ id: 'scry', label: 'Scrying light' },
	{ id: 'wane', label: 'Wane' },
	{ id: 'mist', label: 'Mist' },
	{ id: 'mist_wane', label: 'Mist and wane' },
	{ id: 'echo', label: 'Echo' },
	{ id: 'off', label: 'Off' }
] as const;

export type CoverFx = (typeof COVER_FX)[number]['id'];

export const DEFAULT_COVER_FX: CoverFx = 'scry';

export function coverFx(value: unknown): CoverFx {
	return COVER_FX.some((f) => f.id === value) ? (value as CoverFx) : DEFAULT_COVER_FX;
}

/** Overlay layers an effect draws on the floating cover ("mist_wane" is both). */
export function fxLayers(fx: CoverFx): { scry: boolean; mist: boolean; wane: boolean; echo: boolean } {
	return {
		scry: fx === 'scry',
		mist: fx === 'mist' || fx === 'mist_wane',
		wane: fx === 'wane' || fx === 'mist_wane',
		echo: fx === 'echo'
	};
}

/**
 * Where a floating cover is right now (its bob and sway), so the drop on save starts
 * from there instead of snapping level first.
 */
export function landingFrom(el: Element | null | undefined): { t0: string; r0: string } {
	if (!el) return { t0: '0 0', r0: '0deg' };
	const cs = getComputedStyle(el);
	return {
		t0: cs.translate && cs.translate !== 'none' ? cs.translate : '0 0',
		r0: cs.rotate && cs.rotate !== 'none' ? cs.rotate : '0deg'
	};
}
