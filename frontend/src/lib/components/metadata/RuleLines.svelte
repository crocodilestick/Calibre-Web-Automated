<script lang="ts">
	import type { RuleLine } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { ago, count } from './fields';

	// The rules as an index: what a book ends up with, and the names that lead there.
	let {
		lines,
		query = '',
		onedit,
		ondelete
	}: {
		lines: RuleLine[];
		/** Folded text being looked for; a line then shows the names that match first. */
		query?: string;
		onedit: (line: RuleLine) => void;
		ondelete: (line: RuleLine) => void;
	} = $props();

	const FEW = 6;
	let opened = $state<Set<string>>(new Set());
	const key = (l: RuleLine) => (l.kept ? 'kept' : l.target_names.join('\n'));
	const title = (l: RuleLine) => (l.kept ? 'Kept as they are' : l.targets.length ? l.targets.join(', ') : 'Left out');

	function toggle(k: string) {
		const next = new Set(opened);
		if (!next.delete(k)) next.add(k);
		opened = next;
	}

	/** What the line shows closed: names that match the search, then the most used. */
	function closed(l: RuleLine) {
		const rank = (s: RuleLine['sources'][number]) => (query && s.name.toLowerCase().includes(query) ? 1e12 : 0) + s.hits;
		return [...l.sources].sort((a, b) => rank(b) - rank(a)).slice(0, FEW);
	}
</script>

<ul class="divide-y divide-line/70 overflow-hidden rounded-card border border-line bg-surface">
	{#each lines as line (key(line))}
		{@const k = key(line)}
		{@const all = opened.has(k)}
		<li class="flex items-start gap-2 py-3 pr-2 pl-4 sm:gap-4">
			<div class="grid min-w-0 flex-1 gap-x-6 gap-y-1.5 md:grid-cols-[minmax(0,11rem)_minmax(0,1fr)]">
				<div class="min-w-0">
					<h3 class="font-serif text-xl leading-snug [overflow-wrap:anywhere] {line.kept || !line.targets.length ? 'text-muted italic' : 'text-accent'}">{title(line)}</h3>
					<p class="text-xs text-subtle">{#if line.last_hit}Used {count(line.hits, 'time')}, last {ago(line.last_hit)}{:else}Not used yet{/if}</p>
				</div>
				<ul class="flex flex-wrap items-center gap-1.5 self-center" aria-label="Names it looks for">
					{#each all ? line.sources : closed(line) as s (s.source)}
						<li class="max-w-full rounded-full border border-line bg-surface-2 px-2.5 py-0.5 text-sm [overflow-wrap:anywhere]" title={s.by ? `${s.by}${s.at ? `, ${ago(s.at)}` : ''}` : undefined}>
							{s.name}{#if line.kept}<button type="button" class="ml-1.5 text-subtle hover:text-danger" aria-label="Stop keeping {s.name}" onclick={() => ondelete({ ...line, sources: [s] })}>×</button>{/if}
						</li>
					{/each}
					{#if line.sources.length > FEW}
						<li><button type="button" class="btn-ghost min-h-8 px-2.5 py-0 text-xs text-accent" aria-expanded={all} onclick={() => toggle(k)}>{all ? 'Show fewer' : `${line.sources.length - FEW} more`}</button></li>
					{/if}
				</ul>
			</div>
			<div class="flex shrink-0">
				{#if !line.kept}
					<button type="button" class="grid size-9 place-items-center rounded-md text-subtle hover:bg-surface-2 hover:text-accent" title="Edit" aria-label="Edit the rule for {title(line)}" onclick={() => onedit(line)}><Icon name="pencil" size={15} /></button>
				{/if}
				<button type="button" class="grid size-9 place-items-center rounded-md text-subtle hover:bg-surface-2 hover:text-danger" title="Delete" aria-label="Delete the rule for {title(line)}" onclick={() => ondelete(line)}><Icon name="x" size={15} /></button>
			</div>
		</li>
	{/each}
</ul>
