<script lang="ts">
	import type { BookListItem } from '$api';
	import { BULK_MAX } from '$api';
	import { selection, type MatchingSource } from '$lib/state/selection.svelte';
	import { session } from '$lib/state/session.svelte';
	import SelectToggle from './selection/SelectToggle.svelte';
	import ViewToggle from './ViewToggle.svelte';

	// Select + view switches for a book list. BookGrid draws it above the books; pages with a
	// PageHeader also hand it to the header's `tools`, which shows it from lg up so the hero
	// sits right on the shelf instead of above an empty band.
	let {
		items,
		toggle = true,
		matching = null,
		part = 'all',
		class: klass = ''
	}: {
		items: BookListItem[];
		toggle?: boolean;
		matching?: MatchingSource | null;
		/** `switches`: only Select and the view toggle (for the header). `extras`: only the
		 *  select-page/all/invert row, shown while selecting. */
		part?: 'all' | 'switches' | 'extras';
		class?: string;
	} = $props();
	const switches = $derived(part !== 'extras');
	const extras = $derived(part !== 'switches' && selection.active);

	const selectable = $derived(session.loggedIn && items.length > 0);
	// "Select all N" when the list runs past this page.
	const allCount = $derived(matching && matching.total > items.length ? Math.min(matching.total, BULK_MAX) : 0);
	const allChosen = $derived(allCount > 0 && selection.count >= allCount);
</script>

{#if switches ? (toggle && items.length) || selectable : extras && selectable}
	<div class="flex flex-wrap items-center justify-end gap-2 {klass}">
		{#if extras && selectable}
			<div class="mr-auto flex flex-wrap items-center gap-1">
				<button
					type="button"
					class="btn-ghost min-h-9 px-3 text-sm"
					title="Ctrl+A"
					onclick={() => (selection.allOnPage ? selection.clearPage() : selection.selectPage())}
				>
					{selection.allOnPage ? 'Unselect page' : 'Select page'}
				</button>
				{#if allCount}
					<button
						type="button"
						class="btn-ghost min-h-9 px-3 text-sm disabled:opacity-60"
						disabled={selection.loadingAll || allChosen}
						onclick={() => selection.selectAllMatching()}
						title={matching && matching.total > BULK_MAX ? `Up to ${BULK_MAX} books can be selected at once` : 'Every book in this list, on every page'}
					>
						{selection.loadingAll ? 'Selecting…' : `Select all ${allCount}`}
					</button>
				{/if}
				<button type="button" class="btn-ghost min-h-9 px-3 text-sm" onclick={() => selection.invertPage()} title="Select the books on this page that aren't selected, and unselect the rest">
					Invert
				</button>
				<span class="hidden text-xs text-subtle xl:inline">Shift-click selects a range</span>
			</div>
		{/if}
		{#if switches && selectable}<SelectToggle />{/if}
		{#if switches && toggle && items.length}<ViewToggle />{/if}
	</div>
{/if}
