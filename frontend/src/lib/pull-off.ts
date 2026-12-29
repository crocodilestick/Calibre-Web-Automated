// A book coming off the shelf: from a spine, a 3D book lifts up, turns to show its cover and
// grows to the middle of the screen while the book's page loads, then settles onto the cover
// on that page. From a cover (the cover view) the book lifts off the plank, swings to show
// its spine and comes forward. Skipped (plain navigation) when the library's animation
// toggle is off, which by default follows the system's reduced-motion setting.
import { goto, preloadData } from '$app/navigation';
import { isUprightSpine } from '$lib/spines';
import { bookMotion } from '$lib/state/view.svelte';
import { tick } from 'svelte';

export interface PullOff {
	href: string;
	cover: string | null;
	title: string;
	author: string;
	bg: string;
	fg: string;
	band: string;
	/** What was clicked: a spine standing on the shelf (default) or a face-out cover. */
	from?: 'spine' | 'cover';
}

let busy = false;

export async function pullOff(spine: HTMLElement, book: PullOff) {
	if (busy || !bookMotion.on || typeof Element.prototype.animate !== 'function') return goto(book.href);
	busy = true;
	const fromCover = book.from === 'cover';

	const rect = spine.getBoundingClientRect();
	const vw = window.innerWidth;
	const vh = window.innerHeight;
	// The book model at its final size: a 2:3 cover at most 60% of the screen height.
	const H = Math.min(vh * 0.6, 560);
	const W = H * (2 / 3);
	// Shrunk so its height matches the spine or cover. From a spine the depth makes the spine
	// face as wide as the spine; a cover gives no depth, so use a typical book's.
	const s0 = rect.height / H;
	const D = fromCover ? Math.max(W * 0.13, 18) : Math.max(rect.width / s0, 18);

	const stage = document.createElement('div');
	stage.className = 'pull-off-stage';
	stage.setAttribute('aria-hidden', 'true');
	const bookEl = document.createElement('div');
	bookEl.className = 'pull-off-book';
	bookEl.style.width = `${W}px`;
	bookEl.style.height = `${H}px`;
	bookEl.style.setProperty('--d', `${D}px`);
	bookEl.style.setProperty('--w', `${W}px`);
	bookEl.style.setProperty('--bg', book.bg);
	bookEl.style.setProperty('--fg', book.fg);
	bookEl.style.setProperty('--band', book.band);

	const front = document.createElement('div');
	front.className = 'pull-off-face pull-off-front';
	if (book.cover) {
		// Start with the cover already decoded on screen (the cover view's thumbnail), so the
		// first frames don't wait on a download or decode, and switch to the sharper size once
		// it has decoded off the main thread.
		const img = document.createElement('img');
		img.alt = '';
		const shown = spine.querySelector('img');
		const ready = shown?.complete && shown.naturalWidth > 0 ? shown.currentSrc : null;
		img.src = ready ?? book.cover;
		if (ready && ready !== book.cover) {
			const sharp = new Image();
			sharp.src = book.cover;
			sharp.decode().then(() => (img.src = book.cover!), () => {});
		}
		front.append(img);
	} else {
		front.textContent = book.title;
	}
	const back = document.createElement('div');
	back.className = 'pull-off-face pull-off-back';
	const spineFace = document.createElement('div');
	spineFace.className = 'pull-off-face pull-off-spine';
	if (isUprightSpine(book.title, book.author)) spineFace.classList.add('is-upright');
	const t = document.createElement('span');
	t.textContent = book.title;
	const a = document.createElement('small');
	a.textContent = book.author;
	spineFace.append(t, a);
	const pages = document.createElement('div');
	pages.className = 'pull-off-face pull-off-pages';
	bookEl.append(front, back, spineFace, pages);
	// The dimming is its own layer animated by opacity, which the compositor runs; animating
	// the stage's background colour repainted the whole screen on every frame.
	const shade = document.createElement('div');
	shade.className = 'pull-off-shade';
	stage.append(shade, bookEl);
	document.body.append(stage);

	const at = (cx: number, cy: number, s: number, ry: number, rz = 0) =>
		`translate(${cx - W / 2}px, ${cy - H / 2}px) scale(${s}) rotateY(${ry}deg) rotateZ(${rz}deg)`;
	const cx0 = rect.left + rect.width / 2;
	const cy0 = rect.top + rect.height / 2;
	spine.style.visibility = 'hidden';

	const lift = Math.min(60, rect.height * 0.35);
	const mid = (s0 + 1) / 2;
	const frames: Keyframe[] = fromCover
		? [
				// Face-out: up off the plank, swing open to show the spine, then come forward
				// with a turn back past square so it lands with a little rock.
				{ transform: at(cx0, cy0, s0, 0), offset: 0 },
				{ transform: at(cx0, cy0 - lift * 0.6, s0 * 1.06, 44, -2), offset: 0.24, easing: 'cubic-bezier(.3,0,.2,1)' },
				{ transform: at((cx0 + vw / 2) / 2, (cy0 + vh / 2) / 2 - 40, mid, 62, -5), offset: 0.58 },
				{ transform: at(vw / 2, vh / 2, 0.98, -10, 1), offset: 0.86 },
				{ transform: at(vw / 2, vh / 2, 1, 0, 0), offset: 1 }
			]
		: [
				{ transform: at(cx0, cy0, s0, 90), offset: 0 },
				{ transform: at(cx0, cy0 - lift, s0 * 1.04, 90), offset: 0.22, easing: 'cubic-bezier(.3,0,.2,1)' },
				{ transform: at((cx0 + vw / 2) / 2, (cy0 + vh / 2) / 2 - 40, mid, 40, -4), offset: 0.6 },
				{ transform: at(vw / 2, vh / 2, 1, 0, 0), offset: 1 }
			];
	const fly = bookEl.animate(frames, { duration: 950, easing: 'cubic-bezier(.45,0,.2,1)', fill: 'forwards' });
	const dim = shade.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 950, fill: 'forwards' });

	// Fetch the page now, but only switch to it once the book has left the shelf, so the
	// lift happens in front of the shelf it came from. Early enough that the page has
	// rendered by the time the book reaches the middle, so it never waits there.
	preloadData(book.href).catch(() => {});
	const nav = new Promise<void>((resolve, reject) => setTimeout(() => goto(book.href).then(resolve, reject), 400));
	// The page's own cover stays hidden until the book lands on it (app.css), from its first
	// frame, so two covers never show at once.
	document.documentElement.classList.add('pull-off-flying');

	try {
		await Promise.all([fly.finished, nav]);
		await tick();
		// Settle onto the cover on the book's page, if it is on screen.
		const target = document.querySelector<HTMLElement>('[data-book-cover]');
		const r = target?.getBoundingClientRect();
		if (r && r.width > 0 && r.top < vh) {
			const s1 = r.width / W;
			// One transform animation and one opacity animation per element at a time, so both
			// stay on the compositor. Nothing paints between the cancel and the new animation.
			fly.cancel();
			dim.cancel();
			const settle = bookEl.animate(
				[{ transform: at(vw / 2, vh / 2, 1, 0, 0) }, { transform: at(r.left + r.width / 2, r.top + r.height / 2, s1, 0, -2) }],
				{ duration: 420, easing: 'cubic-bezier(.3,0,.2,1)', fill: 'forwards' }
			);
			shade.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 420, fill: 'forwards' });
			// Have the real cover decoded by the time the book lands on it.
			const real = target?.querySelector('img');
			await Promise.all([settle.finished, real && !real.complete ? Promise.race([real.decode().catch(() => {}), new Promise((r) => setTimeout(r, 300))]) : null]);
		}
		document.documentElement.classList.remove('pull-off-flying');
		await stage.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, fill: 'forwards' }).finished;
	} finally {
		stage.remove();
		spine.style.visibility = '';
		document.documentElement.classList.remove('pull-off-flying');
		busy = false;
	}
}
