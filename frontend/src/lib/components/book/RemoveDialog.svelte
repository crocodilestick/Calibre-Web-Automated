<script lang="ts" module>
	import type { Removal } from '$lib/book/removal';
	export type RemovalKind = Removal['kind'];
</script>

<script lang="ts">
	// The one popup behind every Remove button: out of a library, hidden for a child, or deleted
	// for everybody. It only lists what the account may do; deleting asks a second time.
	import { libraries as api, type LibraryChoice } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { deleteBlockedBy, removals, type Account } from '$lib/book/removal';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';

	let {
		open = $bindable(false),
		ids,
		title,
		libraries,
		hidden = false,
		account,
		hide,
		destroy,
		ondone
	}: {
		open?: boolean;
		ids: number[];
		/** What is removed: a title in quotes, or "3 books". */
		title: string;
		/** The libraries to choose from: those that hold the book. */
		libraries: LibraryChoice[];
		/** Already hidden for this account. */
		hidden?: boolean;
		account: Account;
		hide: () => Promise<unknown>;
		/** Deletes the books and their files. */
		destroy: () => Promise<unknown>;
		/** After a choice worked; the popup is closed by then. */
		ondone: (kind: RemovalKind, message: string, library?: LibraryChoice) => unknown;
	} = $props();

	const task = new Task();
	let dialog = $state<HTMLDialogElement>();
	let sure = $state(false);
	/** How many of the books your Kobo drops when they leave your library. */
	let onKobo = $state(0);

	const choices = $derived(removals(libraries, account, ids.length, hidden));
	const blocked = $derived(account.canDelete ? deleteBlockedBy(libraries, account) : []);
	const losers = $derived(libraries.filter((l) => l.kind !== 'own').map((l) => l.name));

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			sure = false;
			task.error = '';
			dialog.showModal();
			void askKobo();
		} else if (!open && dialog.open) dialog.close();
	});

	async function askKobo() {
		onKobo = 0;
		const own = libraries.find((l) => l.kind === 'own' && l.can_change);
		if (own && session.user?.features?.kobo_sync) onKobo = await api.onKobo(own.id, ids).catch(() => 0);
	}

	function removedFrom(l: LibraryChoice) {
		if (l.kind === 'own') return 'Removed from your library.';
		return l.kind === 'person' ? `Removed from ${l.name}’s library.` : `Removed from ${l.name}.`;
	}

	/** Only asked when at least one of the books is on the Kobo. */
	function koboNote() {
		if (ids.length === 1) return 'It is on your Kobo and disappears from it at the next sync.';
		return onKobo === 1 ? '1 of them is on your Kobo and will disappear from it at the next sync.' : `${onKobo} of them are on your Kobo and will disappear from it at the next sync.`;
	}

	async function choose(c: Removal) {
		if (c.kind === 'delete' && !sure) {
			sure = true;
			return;
		}
		const ok = await task.run(async () => {
			await (c.kind === 'library' ? api.remove(c.library.id, ids) : c.kind === 'hide' ? hide() : destroy());
			return true;
		});
		if (!ok) return;
		open = false;
		ondone(c.kind, c.kind === 'library' ? removedFrom(c.library) : c.kind === 'hide' ? 'Hidden for you.' : 'Deleted.', c.kind === 'library' ? c.library : undefined);
	}
</script>

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	oncancel={(e) => task.busy && e.preventDefault()}
	aria-labelledby="remove-title"
	class="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-card border border-line bg-surface p-0 text-left text-fg shadow-card backdrop:bg-black/60"
>
	<div class="p-5">
		{#if sure}
			<h2 id="remove-title" class="font-serif text-xl [overflow-wrap:anywhere]">Delete {title} for good?</h2>
			<p class="mt-2 text-sm text-muted">
				The files go too, and this can’t be undone.{#if losers.length}{' '}<strong class="text-fg">It also goes from: {losers.join(', ')}.</strong>{:else if account.hasLibraries && ids.length > 1}{' '}Everybody who has them loses them.{/if}
			</p>
		{:else}
			<h2 id="remove-title" class="font-serif text-xl [overflow-wrap:anywhere]">Remove {title}?</h2>
			<ul class="mt-4 grid gap-2">
				{#each choices as c (c.kind === 'library' ? c.library.id : c.kind)}
					<li>
						<button
							type="button"
							class="flex w-full items-start gap-3 rounded-xl border px-3 py-2.5 text-left transition-colors disabled:opacity-60 {c.kind === 'delete'
								? 'border-danger/40 text-danger hover:border-danger hover:bg-danger/10'
								: 'border-line hover:border-accent hover:bg-surface-2'}"
							disabled={task.busy}
							onclick={() => choose(c)}
						>
							<span class="mt-0.5 shrink-0"><Icon name={c.kind === 'delete' ? 'alert' : c.kind === 'hide' ? 'eye_off' : 'library'} size={16} /></span>
							<span class="min-w-0">
								<span class="block text-sm font-medium [overflow-wrap:anywhere]">{c.label}</span>
								<span class="block text-xs text-muted">
									{c.help}{#if onKobo && c.kind === 'library' && c.library.kind === 'own'}{' '}<strong class="text-fg">{koboNote()}</strong>{/if}
								</span>
							</span>
						</button>
					</li>
				{/each}
			</ul>
			{#if blocked.length}
				<p class="mt-3 text-xs text-subtle">Only an administrator can delete it from CWA, because {blocked.join(', ')} {blocked.length === 1 ? 'has' : 'have'} it too.</p>
			{/if}
		{/if}
		{#if task.error}<p role="alert" class="mt-3 text-sm text-danger">{task.error}</p>{/if}
		<div class="mt-5 flex flex-wrap justify-end gap-2">
			{#if sure}
				<button type="button" class="btn-ghost" disabled={task.busy} onclick={() => ((sure = false), (task.error = ''))}>Back</button>
				<button type="button" class="btn-outline border-danger text-danger" disabled={task.busy} onclick={() => choose({ kind: 'delete', label: '', help: '' })}>
					{task.busy ? 'Deleting…' : 'Delete for good'}
				</button>
			{:else}
				<button type="button" class="btn-ghost" disabled={task.busy} onclick={() => (open = false)}>Cancel</button>
			{/if}
		</div>
	</div>
</dialog>
