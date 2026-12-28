<script lang="ts">
	import { goto, invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import type { MagicShelf } from '$api';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import MagicShelfForm from '$lib/components/shelves/MagicShelfForm.svelte';
	import { session } from '$lib/state/session.svelte';

	/** "Save as magic shelf" on a filtered list brings its rules along. */
	const start = (() => {
		try {
			return JSON.parse(page.url.searchParams.get('rules') ?? 'null');
		} catch {
			return null;
		}
	})();

	async function created(shelf: MagicShelf) {
		await invalidate('app:session');
		await goto(`${base}/magic-shelves/${shelf.id}`);
	}
</script>

<svelte:head><title>New magic shelf · CWA</title></svelte:head>

<PageHeader heading="A new *magic shelf.*" subtitle="It fills itself with every book that matches its rules." />

{#if session.loggedIn}
	<div class="max-w-3xl">
		<MagicShelfForm {start} onsaved={created} oncancel={() => history.back()} />
	</div>
{:else}
	<p class="rounded-xl border border-dashed border-line px-6 py-12 text-center font-serif text-lg text-muted italic">
		Sign in to create magic shelves. <a class="text-accent underline" href="{base}/shelves">Back to the shelves</a>
	</p>
{/if}
