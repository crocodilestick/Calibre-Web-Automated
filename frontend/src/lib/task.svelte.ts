import { ApiError } from '$api';

/** Busy / error / done state for one button's API call. */
export class Task {
	busy = $state(false);
	error = $state('');
	done = $state('');

	async run<T>(call: () => Promise<T>, doneMessage = ''): Promise<T | undefined> {
		this.busy = true;
		this.error = '';
		this.done = '';
		try {
			const result = await call();
			this.done = doneMessage;
			return result;
		} catch (e) {
			this.error = e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e);
			return undefined;
		} finally {
			this.busy = false;
		}
	}
}

/** "config_log_level" style keys as labels. */
export function humanize(key: string) {
	const words = key.replace(/_/g, ' ').trim();
	return words.charAt(0).toUpperCase() + words.slice(1);
}
