/**
 * Opening a setting from search: the link ends in #find=<label>. Once the page has
 * rendered, find the element showing that label, scroll it to the middle, focus its
 * control and flash it in brass.
 */

import { __t } from '$lib/i18n';

const PREFIX = '#find=';

export function findTarget(hash: string): string | null {
	if (!hash.startsWith(PREFIX)) return null;
	try {
		return decodeURIComponent(hash.slice(PREFIX.length)) || null;
	} catch {
		return null;
	}
}

const norm = (t: string) => t.replace(/\s+/g, ' ').trim().replace(/[:…]$/, '').trim().toLowerCase();

/** The element that best stands for the setting labelled `label` within `root`. */
export function locate(root: ParentNode, label: string): HTMLElement | null {
	// A link written in English (the docs) still finds the translated label.
	const want = [norm(label), norm(__t(label))];
	const doc = (root as Node).ownerDocument ?? (root as Document);
	const walker = doc.createTreeWalker(root as Node, NodeFilter.SHOW_TEXT);
	let node: Node | null;
	while ((node = walker.nextNode())) {
		if (!want.includes(norm(node.textContent ?? ''))) continue;
		const el = node.parentElement;
		if (!el || el.closest('[aria-hidden="true"], option, script')) continue;
		// A section title stands for its whole section; anything else for its field.
		if (el.matches('h2') && el.closest('section')) return el.closest('section') as HTMLElement;
		return (el.closest('label, fieldset, [data-setting]') as HTMLElement | null) ?? el.parentElement ?? el;
	}
	return null;
}

const FLASH = 'search-reveal';

/** Wait for the label to render (pages load their data first), then reveal it. */
export function reveal(label: string, root: () => ParentNode | null = () => document.querySelector('main')): () => void {
	let cancelled = false;
	let timer: ReturnType<typeof setTimeout> | undefined;
	const started = Date.now();
	const attempt = () => {
		if (cancelled) return;
		const scope = root();
		const el = scope ? locate(scope, label) : null;
		if (!el) {
			if (Date.now() - started < 5000) timer = setTimeout(attempt, 120);
			return;
		}
		el.scrollIntoView({ block: 'center', behavior: 'smooth' });
		const control = el.querySelector<HTMLElement>('input:not([type=hidden]), select, textarea, button');
		control?.focus({ preventScroll: true });
		el.classList.remove(FLASH);
		void el.offsetWidth; // restart the animation when the same setting is opened twice
		el.classList.add(FLASH);
		timer = setTimeout(() => el.classList.remove(FLASH), 2600);
	};
	attempt();
	return () => {
		cancelled = true;
		clearTimeout(timer);
	};
}
