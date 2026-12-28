<script lang="ts">
	import { goto } from '$app/navigation';
	import { page as current } from '$app/state';
	import { withParams } from '$lib/paging';
	import Icon from './Icon.svelte';

	let { page, pages }: { page: number; pages: number } = $props();

	// 1 … 4 5 [6] 7 8 … 20
	const numbers = $derived.by(() => {
		const out: (number | null)[] = [];
		for (let n = 1; n <= pages; n++) {
			if (n === 1 || n === pages || Math.abs(n - page) <= 2) out.push(n);
			else if (out[out.length - 1] !== null) out.push(null);
		}
		return out;
	});

	const href = (n: number) => withParams(current.url, { page: n === 1 ? null : n });

	// Removing the last page's books leaves its address past the end: go to what is now the last.
	$effect(() => {
		const last = Math.max(pages, 1);
		if (page > last) goto(href(last), { replaceState: true, keepFocus: true, noScroll: true });
	});
</script>

{#if pages > 1}
	<nav class="mt-10 flex flex-wrap items-center justify-center gap-1" aria-label="Pagination">
		{#if page > 1}
			<a class="btn-ghost px-2" href={href(page - 1)} aria-label="Previous page">
				<Icon name="chevron_left" />
			</a>
		{/if}
		{#each numbers as n, i (n ?? `gap-${i}`)}
			{#if n === null}
				<span class="px-2 text-subtle">…</span>
			{:else if n === page}
				<span class="btn-primary min-w-9 px-2" aria-current="page">{n}</span>
			{:else}
				<a class="btn-ghost min-w-9 px-2" href={href(n)}>{n}</a>
			{/if}
		{/each}
		{#if page < pages}
			<a class="btn-ghost px-2" href={href(page + 1)} aria-label="Next page">
				<Icon name="chevron_right" />
			</a>
		{/if}
	</nav>
{/if}
