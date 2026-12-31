<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { withParams } from '$lib/paging';
	import { columnSorts, type SortOption } from '$lib/sorts';
	import { session } from '$lib/state/session.svelte';

	let { value, options }: { value: string; options: SortOption<string>[] } = $props();
	// Page sorts need calibre 9 page counts.
	const shown = $derived([
		...(session.user?.features?.page_counts ? options : options.filter((o) => !o.value.startsWith('pages'))),
		...(options.some((o) => o.value === 'ratingdesc') ? columnSorts(session.user?.custom_columns) : [])
	]);

	function change(event: Event) {
		const sort = (event.currentTarget as HTMLSelectElement).value;
		goto(withParams(page.url, { sort, page: null }), { keepFocus: true, noScroll: true });
	}
</script>

<label class="flex items-center gap-2 text-sm text-muted">
	<span class="hidden sm:inline">Sort</span>
	<select class="input w-auto py-1.5 pr-8" {value} onchange={change}>
		{#each shown as option (option.value)}
			<option value={option.value}>{option.label}</option>
		{/each}
	</select>
</label>
