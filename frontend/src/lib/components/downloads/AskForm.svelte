<script lang="ts">
	import { ApiError, sources, upcoming, type BookDownload, type SourcesStatus } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import LibraryPicker from '$lib/components/LibraryPicker.svelte';
	import { session } from '$lib/state/session.svelte';

	// Ask an admin for a book by title, when no download source has it.
	let {
		title: startTitle = '',
		status = null,
		onasked
	}: { title?: string; status?: SourcesStatus | null; onasked?: (d: BookDownload) => void } = $props();

	// svelte-ignore state_referenced_locally
	let title = $state(startTitle);
	let author = $state('');
	let note = $state('');
	let sendToEreader = $state(false);
	/** Put it on the Upcoming list, so CWA searches the sources again by itself. */
	let keepLooking = $state(false);
	const offerLooking = $derived(!!session.user?.features?.upcoming && !!status?.searchable);
	let into = $state<number[]>();
	const child = $derived(!!session.user?.is_child);
	let busy = $state(false);
	let error = $state('');
	let done = $state('');
	/** The title and author the server says the library already has; asking again insists. */
	let owned = $state('');
	const key = $derived(`${title.trim()}|${author.trim()}`);
	const offerSend = $derived(!!status?.can_send_to_ereader && !status?.auto_send);

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		error = done = '';
		try {
			const common = { title: title.trim(), note: note.trim(), send_to_ereader: offerSend && sendToEreader, force: owned === key, libraries: into };
			if (offerLooking && keepLooking) {
				const r = await upcoming.add({ ...common, authors: [author.trim()], out: true });
				done = r.duplicate
					? 'You already wait for this one.'
					: `“${r.entry.book.title}” is on your Upcoming list.${r.entry.state === 'waiting_approval' ? ' CWA starts looking once an admin approves it.' : ''}`;
			} else {
				const r = await sources.ask({ ...common, author: author.trim() });
				done = child ? 'Asked. A grown-up will have a look.' : r.duplicate ? 'You already asked for this one.' : `Asked for “${r.download.title}”.`;
				onasked?.(r.download);
			}
			title = author = note = owned = '';
		} catch (e) {
			if (e instanceof ApiError && e.code === 'already_in_library') owned = key;
			else error = e instanceof ApiError ? e.message : 'Could not reach the server.';
		} finally {
			busy = false;
		}
	}
</script>

<form onsubmit={submit} class="max-w-xl" aria-label="Ask for a book">
	{#if done}<Notice kind="success">{done}</Notice>{/if}
	{#if error}<Notice kind="error">{error}</Notice>{/if}
	{#if owned && owned === key}<Notice kind="error">The library already seems to have this book. Press the button again to ask anyway.</Notice>{/if}
	<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
		<label class="text-sm">Title <input class="input mt-1" bind:value={title} required maxlength="500" /></label>
		<label class="text-sm">Author <input class="input mt-1" bind:value={author} required={offerLooking && keepLooking} maxlength="500" /></label>
		<label class="text-sm sm:col-span-2"
			>Note (optional)
			<input class="input mt-1" bind:value={note} maxlength="500" placeholder="Edition, language, a link…" />
		</label>
	</div>
	<div class="mt-4"><LibraryPicker bind:value={into} disabled={busy} /></div>
	{#if offerLooking}
		<label class="mt-4 flex items-center gap-2 text-sm">
			<input type="checkbox" class="size-4 accent-[var(--ns-brass)]" bind:checked={keepLooking} />
			Keep looking: search again every day, later every week
		</label>
	{/if}
	{#if offerSend}
		<label class="mt-4 flex items-center gap-2 text-sm">
			<input type="checkbox" class="size-4 accent-[var(--ns-brass)]" bind:checked={sendToEreader} />
			Send it to my e-reader when it arrives
		</label>
	{/if}
	<p class="mt-3 text-xs text-subtle">
		{offerLooking && keepLooking ? 'CWA adds the book when a source has it.' : child ? 'A grown-up sees what you ask for.' : 'An admin sees your request and adds the book if they can.'}{status?.requested_shelf ? ' It then goes on your Requested shelf.' : ''}
	</p>
	<button class="btn-primary mt-4" type="submit" disabled={busy || !title.trim()}>{busy ? 'Sending…' : 'Ask for this book'}</button>
</form>
