// Rows a person hid on the Tasks page. Nothing changes on the server: the list belongs to this
// browser, one per account.
const KEY = 'cwa-hidden-tasks';
/** The oldest are forgotten beyond this. The page never lists nearly as many rows. */
export const MAX_HIDDEN = 1000;

class HiddenTasks {
	keys = $state.raw<ReadonlySet<string>>(new Set());
	private slot = KEY;

	/** Use this account's list. */
	load(userId: number) {
		this.slot = `${KEY}:${userId}`;
		this.keys = new Set(this.read());
	}

	private read(): string[] {
		try {
			const list: unknown = JSON.parse(localStorage.getItem(this.slot) ?? '[]');
			return Array.isArray(list) ? list.filter((k): k is string => typeof k === 'string') : [];
		} catch {
			return [];
		}
	}

	private save(keys: Set<string>) {
		const list = [...keys].slice(-MAX_HIDDEN);
		this.keys = new Set(list);
		try {
			if (list.length) localStorage.setItem(this.slot, JSON.stringify(list));
			else localStorage.removeItem(this.slot);
		} catch {
			// Private mode: hidden until the page is closed.
		}
	}

	// Both start from what is stored too, so two open tabs don't undo each other.
	hide(keys: string[]) {
		this.save(new Set([...this.read(), ...this.keys, ...keys]));
	}

	show(keys: string[]) {
		const back = new Set(keys);
		this.save(new Set([...this.read(), ...this.keys].filter((k) => !back.has(k))));
	}
}

export const hiddenTasks = new HiddenTasks();
