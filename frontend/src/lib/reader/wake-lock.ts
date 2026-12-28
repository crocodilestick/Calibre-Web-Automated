/** Keeps the screen on while reading (#1093) until the returned function is called.
 * Browsers drop the lock when the tab is hidden, so it is taken again on return. Needs
 * HTTPS or localhost; does nothing otherwise. */
export function keepAwake(): () => void {
	if (!('wakeLock' in navigator)) return () => {};
	let lock: WakeLockSentinel | null = null;
	let stopped = false;
	const take = async () => {
		if (stopped || document.visibilityState !== 'visible' || (lock && !lock.released)) return;
		try {
			lock = await navigator.wakeLock.request('screen');
			if (stopped) lock.release();
		} catch {
			// Refused (battery saver, permissions policy): reading still works.
		}
	};
	take();
	document.addEventListener('visibilitychange', take);
	return () => {
		stopped = true;
		document.removeEventListener('visibilitychange', take);
		lock?.release().catch(() => {});
	};
}
