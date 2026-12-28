<script lang="ts">
	import { untrack } from 'svelte';
	import { shelves, type Shelf, type ShelfInput } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';

	let {
		shelf = null,
		onsaved,
		oncancel
	}: { shelf?: Shelf | null; onsaved: (shelf: Shelf) => void; oncancel?: () => void } = $props();

	const initial = untrack(() => shelf);
	let name = $state(initial?.name ?? '');
	let isPublic = $state(initial?.is_public ?? false);
	let koboSync = $state(initial?.kobo_sync ?? false);
	const task = new Task();
	// Others who may edit a public shelf can't take it away from everybody.
	const mayPublish = $derived(session.can('edit_shelfs') && (!initial?.is_public || initial.is_owner || session.can('admin')));
	// Shown once the server has Kobo sync on, or when the shelf already syncs (so it can be turned off).
	const showKobo = $derived(!!session.user?.features?.kobo_sync || !!initial?.kobo_sync);

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		const trimmed = name.trim();
		if (!trimmed) return void (task.error = 'Give the shelf a name.');
		const body: ShelfInput = {};
		if (!initial || trimmed !== initial.name) body.name = trimmed;
		if (mayPublish && (!initial || isPublic !== initial.is_public)) body.is_public = isPublic;
		if (showKobo && (!initial || koboSync !== initial.kobo_sync)) body.kobo_sync = koboSync;
		if (initial && !Object.keys(body).length) return oncancel?.();
		const saved = await task.run(() =>
			initial ? shelves.update(initial.id, body) : shelves.create({ ...body, name: trimmed })
		);
		if (saved) onsaved(saved);
	}
</script>

<form class="space-y-3" onsubmit={submit}>
	<label class="block">
		<span class="eyebrow mb-1.5 block">Shelf name</span>
		<input class="input" bind:value={name} required maxlength="100" placeholder="Summer reading" />
	</label>
	{#if mayPublish}
		<Toggle bind:checked={isPublic} label="Public" hint="Every user can see it, and users who may edit shelves can change it." />
	{/if}
	{#if showKobo}
		<Toggle bind:checked={koboSync} label="Sync to Kobo" hint="The shelf appears on your Kobo as a collection at the next sync. Removing a book on the Kobo takes it off this shelf too." />
	{/if}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	<div class="flex flex-wrap gap-2">
		<button class="btn-primary" disabled={task.busy}>
			{task.busy ? 'Saving…' : initial ? 'Save' : 'Create shelf'}
		</button>
		{#if oncancel}<button type="button" class="btn-ghost" onclick={oncancel} disabled={task.busy}>Cancel</button>{/if}
	</div>
</form>
