import { ApiError, api } from '$api';

/** Waits between checks: quick at first, then once a minute for a server that stays away. */
const WAITS = [2000, 3000, 5000, 10000, 20000, 30000, 60000];

/** Whether CWA itself answers. A proxy in front of a stopped CWA says 502 to 504. */
export async function serverAnswers(): Promise<boolean> {
	try {
		await api.get('/auth/csrf');
		return true;
	} catch (e) {
		return e instanceof ApiError && ![502, 503, 504].includes(e.status);
	}
}

/**
 * Calls `back` once `check` says yes. Checks at growing intervals, and at once when
 * the device comes back online or the person returns to the app. Returns a function that stops it.
 */
export function whenServerIsBack(back: () => void, check: () => Promise<boolean>): () => void {
	let timer: ReturnType<typeof setTimeout> | undefined;
	let tries = 0;
	let checking = false;
	let stopped = false;

	const plan = () => {
		timer = setTimeout(look, WAITS[Math.min(tries++, WAITS.length - 1)]);
	};
	async function look() {
		if (checking || stopped) return;
		clearTimeout(timer);
		// A page in the background waits until someone looks at it again.
		if (document.visibilityState === 'hidden') return;
		checking = true;
		const answered = await check();
		checking = false;
		if (stopped) return;
		if (answered) {
			stop();
			back();
		} else plan();
	}
	function now() {
		tries = 0;
		look();
	}
	function stop() {
		stopped = true;
		clearTimeout(timer);
		window.removeEventListener('online', now);
		document.removeEventListener('visibilitychange', now);
	}

	window.addEventListener('online', now);
	document.addEventListener('visibilitychange', now);
	plan();
	return stop;
}

const RELOADS = 'cwa-reconnects';

/**
 * Whether the page may reload itself now. The first three reloads are free, for a connection
 * that comes and goes. After that it is one a minute, so a page that keeps failing while the
 * server answers doesn't flicker. Ten quiet minutes start the count again.
 */
export function mayReload(at = Date.now(), store: Pick<Storage, 'getItem' | 'setItem'> = sessionStorage): boolean {
	try {
		const recent = (JSON.parse(store.getItem(RELOADS) ?? '[]') as number[]).filter((t) => at - t < 600000);
		if (recent.length >= 3 && at - recent[recent.length - 1] < 60000) return false;
		store.setItem(RELOADS, JSON.stringify([...recent, at]));
		return true;
	} catch {
		return false; // storage is off, so nothing counts the reloads: leave it to the button
	}
}
