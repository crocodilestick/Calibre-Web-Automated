<script lang="ts">
	import { metadataManager, type ValueChange } from '$api';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { FIELD_INFO, ago, count, nameList } from '$lib/components/metadata/fields';
	import { notice, sayError, undo } from '$lib/components/metadata/notice.svelte';

	let { data } = $props();
	const info = $derived(FIELD_INFO[data.field]);

	const ICON = { merge: 'merge', delete: 'x', rules: 'wand_sparkles' } as const;

	/** The names that went, "and 40 more" for those the list doesn't keep. */
	function names({ summary }: ValueChange) {
		const most = summary.from.slice(0, 6);
		const rest = summary.from_count - most.length;
		return rest > 0 ? `${nameList(most).replace(' and ', ', ')} and ${rest} more` : nameList(most);
	}

	let asking = $state(false);
	let picked = $state<ValueChange | null>(null);
	let plan = $state<{ books: number; skipped: number; rules: number } | null>(null);

	async function ask(change: ValueChange) {
		picked = change;
		plan = null;
		try {
			plan = await metadataManager.undoPreview(data.field, change.id);
			asking = true;
		} catch (e) {
			sayError(e);
		}
	}
</script>

{#if !data.changes.length}
	<p class="rounded-xl border border-dashed border-line px-6 py-16 text-center font-serif text-xl text-muted italic">Nothing changed yet. Merges, renames and deletes show up here and can be undone.</p>
{:else}
	<p class="mb-5 max-w-2xl text-sm text-muted">The last 100 changes to the library's {info.plural}. Undo gives the books their old {info.plural} back; a book edited since keeps its edit.</p>
	<ol class="divide-y divide-line/70 overflow-hidden rounded-card border border-line bg-surface">
		{#each data.changes as c (c.id)}
			<li class="flex items-start gap-3 px-4 py-3">
				<Icon name={ICON[c.kind]} size={16} class="mt-1 shrink-0 {c.undone_at ? 'text-subtle' : 'text-accent'}" />
				<div class="min-w-0 flex-1 {c.undone_at ? 'text-subtle' : ''}">
					<p class="[overflow-wrap:anywhere]">
						{#if !c.summary.from_count}Rule added: {nameList(c.summary.to)}{:else if c.summary.to.length && c.kind !== 'rules'}{names(c)} became <span class="font-serif text-lg">{c.summary.to.join(', ')}</span>{:else if c.kind === 'rules'}Rules changed {names(c)}{:else}Deleted {names(c)}{/if}
					</p>
					<p class="mt-0.5 text-xs text-subtle">
						{count(c.books, 'book')} · {c.made_by} · {ago(c.made_at)}{#if c.summary.rules}<span class="ml-1">· {count(c.summary.rules, 'rule')} changed</span>{/if}
					</p>
				</div>
				{#if c.undone_at}
					<span class="mt-1 shrink-0 text-xs text-subtle">Undone {ago(c.undone_at)}</span>
				{:else}
					<button class="btn-outline min-h-9 shrink-0 py-1" disabled={notice.undoing} onclick={() => ask(c)}>Undo</button>
				{/if}
			</li>
		{/each}
	</ol>
{/if}

<ConfirmDialog bind:open={asking} title="Undo this change?" confirmLabel="Undo" onconfirm={() => picked && undo(data.field, picked.id)}>
	{#if plan}
		<ul class="list-disc space-y-1 pl-4">
			<li>{count(plan.books, 'book goes', 'books go')} back to how {plan.books === 1 ? 'it was' : 'they were'}.</li>
			{#if plan.skipped}<li>{count(plan.skipped, 'book was', 'books were')} edited or deleted since, and {plan.skipped === 1 ? 'stays' : 'stay'} as is.</li>{/if}
			{#if plan.rules}<li>{count(plan.rules, 'rule', 'rules')} made or changed with it: also back to before.</li>{/if}
		</ul>
	{/if}
</ConfirmDialog>
