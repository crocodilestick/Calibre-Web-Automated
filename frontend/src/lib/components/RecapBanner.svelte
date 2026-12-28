<script lang="ts">
	import { base } from '$app/paths';
	import type { RecapTeaser } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { session } from '$lib/state/session.svelte';

	let { teaser }: { teaser: RecapTeaser | null } = $props();

	const key = $derived(teaser?.year && session.user ? `cwa:recap-dismissed:${session.user.id}:${teaser.year}` : null);
	let dismissed = $state(false);
	$effect(() => {
		dismissed = !key || localStorage.getItem(key) === '1';
	});
	function dismiss() {
		if (key) localStorage.setItem(key, '1');
		dismissed = true;
	}
	const year = $derived(teaser?.year ?? null);
	const thisYear = new Date().getFullYear();
</script>

{#if year && teaser && teaser.count > 0 && !dismissed}
	<aside
		class="relative mb-8 flex flex-wrap items-center gap-x-6 gap-y-3 overflow-hidden rounded-lg border border-accent/40 bg-surface px-5 py-4 pr-12"
		aria-label="Your year in books"
	>
		<span class="hidden items-end gap-[3px] sm:flex" aria-hidden="true">
			{#each ['#c1543a', '#e0b04a', '#6c8fb8', '#2f5d50', '#8a3b4e'] as c, i (c)}
				<span class="block w-2 rounded-t-[2px]" style="height:{22 + ((i * 7) % 12)}px;background:{c}"></span>
			{/each}
		</span>
		<div class="min-w-0 flex-1 basis-60">
			<p class="font-serif text-2xl leading-tight">Your <span class="text-accent italic">{year} in books</span> is ready</p>
			<p class="text-sm text-muted">{teaser.count} {teaser.count === 1 ? 'book' : 'books'} finished, month by month, with an image to share.</p>
		</div>
		<a class="btn-brass" href="{base}/recap{year === thisYear ? '' : `?year=${year}`}"><Icon name="sparkles" size={16} /> Open</a>
		<button class="btn-ghost absolute top-2 right-2" onclick={dismiss} aria-label="Hide until next year"><Icon name="x" size={16} /></button>
	</aside>
{/if}
