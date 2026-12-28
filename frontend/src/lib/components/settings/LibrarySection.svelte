<script lang="ts">
	// Your own library: keep it to yourself, and whose books come in without a question.
	import { invalidate } from '$app/navigation';
	import { libraries } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';

	const task = new Task();
	const mine = $derived(session.user?.is_child ? null : session.myLibrary);
	let trusted = $state<{ id: number; name: string }[]>([]);

	$effect(() => {
		if (mine) libraries.offers().then((r) => (trusted = r.trusted)).catch(() => {});
	});

	async function setPrivate(on: boolean) {
		await task.run(() => libraries.setPrivate(on), 'Saved.');
		await invalidate('app:session');
	}

	async function ask(person: { id: number; name: string }) {
		const ok = await task.run(() => libraries.trust(person.id, false).then(() => true), `${person.name} asks first from now on.`);
		if (ok) trusted = trusted.filter((t) => t.id !== person.id);
	}
</script>

{#if mine}
	<Section id="library" title="My library" description="Only you add and remove books here. Your Kobo, KOReader, OPDS and automatic emails follow it.">
		{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
		{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}
		<Toggle
			bind:checked={() => mine.is_private, setPrivate}
			disabled={task.busy}
			label="Private"
			hint="Nobody can open your library, and books that are only in it stay hidden from everyone but administrators."
		/>
		{#if trusted.length}
			<p class="mt-4 text-sm">Books from these people go in without asking you</p>
			<ul class="mt-2 divide-y divide-line">
				{#each trusted as person (person.id)}
					<li class="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
						<span class="min-w-0 break-words">{person.name}</span>
						<button type="button" class="btn-ghost" disabled={task.busy} onclick={() => ask(person)} aria-label="Ask me first about books from {person.name}">Ask me first</button>
					</li>
				{/each}
			</ul>
		{/if}
	</Section>
{/if}
