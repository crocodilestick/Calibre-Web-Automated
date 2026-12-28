/** Keeps an open window on the visible screen of a phone. dvh leaves out the browser's bars but
 *  not the on-screen keyboard, so this follows the visual viewport in --visible-top and
 *  --visible-height. Pinch zoom shrinks that too; then the window keeps its full size.
 *  Returns what stops it. */
export function fitVisibleScreen(el: HTMLElement): (() => void) | undefined {
	const vv = window.visualViewport;
	if (!vv) return;
	const fit = () => {
		if (vv.scale > 1.01) {
			el.style.removeProperty('--visible-top');
			el.style.removeProperty('--visible-height');
			return;
		}
		el.style.setProperty('--visible-top', `${vv.offsetTop}px`);
		el.style.setProperty('--visible-height', `${vv.height}px`);
	};
	fit();
	vv.addEventListener('resize', fit);
	vv.addEventListener('scroll', fit);
	return () => {
		vv.removeEventListener('resize', fit);
		vv.removeEventListener('scroll', fit);
	};
}
