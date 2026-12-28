<script lang="ts">
	// "Fetch metadata" for the selected books: fill gaps or replace, which details, and off it
	// goes in the background (POST /books/bulk/refresh). The results have a page of their own.
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { metadataRefresh, REFRESH_FIELDS, type RefreshMode, type RefreshOverview } from '$api';
	import type { FetchedField } from '$lib/api/metadata';
	import Icon from '$lib/components/Icon.svelte';
	import { FIELD_LABEL } from '$lib/fetched-metadata';
	import { plural } from '$lib/i18n';
	import { Task } from '$lib/task.svelte';

	let { open = $bindable(false), ids }: { open?: boolean; ids: number[] } = $props();

	const MODES: { mode: RefreshMode; label: string; hint: string }[] = [
		{ mode: 'fill', label: 'Fill gaps', hint: 'Only what a book is missing. Nothing that is there changes.' },
		{ mode: 'replace', label: "Replace what's there", hint: 'What the providers have wins. New tags and identifiers join the ones a book has.' }
	];
	// These two decide which book it is, and which folder it is in: replaced only when asked for.
	const NAMING: FetchedField[] = ['title', 'authors'];

	let dialog = $state<HTMLDialogElement>();
	let offer = $state<RefreshOverview | null>(null);
	let mode = $state<RefreshMode>('fill');
	let picked = $state<FetchedField[] | null>(null);
	const load = new Task();
	const start = new Task();

	const usual = $derived((offer?.fields ?? []).filter((f) => mode === 'fill' || !NAMING.includes(f)));
	const fields = $derived(picked ?? usual);
	const renames = $derived(mode === 'replace' && fields.some((f) => NAMING.includes(f)));

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			mode = 'fill';
			picked = null;
			start.error = '';
			dialog.showModal();
			load.run(() => metadataRefresh.overview()).then((o) => o && (offer = o));
		} else if (!open && dialog.open) dialog.close();
	});

	function toggle(f: FetchedField) {
		picked = fields.includes(f) ? fields.filter((x) => x !== f) : [...fields, f];
	}

	async function go() {
		const started = await start.run(() => metadataRefresh.start(ids, mode, fields));
		if (!started) return;
		open = false;
		await goto(`${base}/metadata/fetches?run=${started.run.id}`);
	}
</script>

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	class="m-auto max-h-[92dvh] w-[min(36rem,calc(100vw-2rem))] overflow-y-auto rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
	aria-labelledby="refresh-title"
>
	<div class="p-5">
		<p class="eyebrow">{plural(ids.length, 'book')}</p>
		<h2 id="refresh-title" class="font-serif text-2xl">Fetch metadata</h2>
		<p class="mt-1 text-sm text-muted">CWA asks your providers about each book, a few seconds apiece, in the background. You can undo it for one book or for all of them.</p>

		<fieldset class="mt-5 grid gap-2">
			<legend class="eyebrow mb-2">When a book already has metadata</legend>
			{#each MODES as m (m.mode)}
				<label class="flex cursor-pointer items-start gap-3 rounded-xl border px-3.5 py-3 transition-colors {mode === m.mode ? 'border-accent bg-accent/10' : 'border-line hover:border-accent/60'}">
					<input type="radio" class="mt-1 accent-accent" name="refresh-mode" value={m.mode} bind:group={mode} />
					<span><span class="block font-medium">{m.label}</span><span class="block text-sm text-muted">{m.hint}</span></span>
				</label>
			{/each}
		</fieldset>

		<fieldset class="mt-5">
			<legend class="eyebrow mb-2">Details to fetch</legend>
			<div class="flex flex-wrap gap-2">
				{#each REFRESH_FIELDS as f (f)}
					{@const on = fields.includes(f)}
					<button type="button" aria-pressed={on} disabled={!offer} class="chip min-h-9 gap-1.5 text-sm {on ? '!border-accent !text-accent' : 'opacity-70'}" onclick={() => toggle(f)}>
						{#if on}<Icon name="check" size={13} />{/if}{FIELD_LABEL[f]}
					</button>
				{/each}
			</div>
			{#if renames && offer?.removes_duplicates}
				<p class="mt-3 text-sm text-muted">Automatic duplicate removal is on: a book that turns out to be a second copy under its new title or author can be removed.</p>
			{/if}
		</fieldset>

		{#if offer && !offer.available}<p class="mt-4 text-sm text-danger" role="alert">The background worker isn't running, so nothing can be fetched right now.</p>{/if}
		{#if load.error || start.error}
			<p class="mt-4 flex items-start gap-2 text-sm text-danger" role="alert"><Icon name="alert" size={16} />{load.error || start.error}</p>
		{/if}

		<div class="mt-6 flex flex-wrap items-center justify-end gap-2">
			{#if offer?.runs.length}<a class="mr-auto text-sm text-accent hover:underline" href="{base}/metadata/fetches" onclick={() => (open = false)}>Earlier fetches</a>{/if}
			<button type="button" class="btn-ghost" onclick={() => (open = false)}>Cancel</button>
			<button type="button" class="btn-primary" disabled={!offer?.available || !fields.length || start.busy} onclick={go}>
				{start.busy ? 'Starting…' : `Fetch for ${plural(ids.length, 'book')}`}
			</button>
		</div>
	</div>
</dialog>
