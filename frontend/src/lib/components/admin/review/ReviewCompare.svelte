<script lang="ts">
	// The fields a metadata fetch changed: the file's value beside the fetched one, pick either.
	import type { ReviewField, ReviewSide } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import { FIELD_LABELS, valueText } from './labels';

	let {
		fields,
		picks,
		title,
		author,
		seed,
		onpick
	}: {
		fields: ReviewField[];
		picks: Record<string, ReviewSide>;
		title: string;
		author: string;
		seed: number;
		onpick: (name: string, side: ReviewSide) => void;
	} = $props();

	const SIDES: { side: ReviewSide; label: string }[] = [
		{ side: 'file', label: 'From the file' },
		{ side: 'fetched', label: 'Fetched' }
	];
	// With one source, the line above the fields already names it.
	const many = $derived(new Set(fields.map((f) => f.provider)).size > 1);
	const chosen = (f: ReviewField): ReviewField['current'] => picks[f.name] ?? f.current;
</script>

<div class="ledger">
	<div class="heads" aria-hidden="true">
		<span></span>
		{#each SIDES as s (s.side)}<span class="eyebrow">{s.label}</span>{/each}
	</div>
	{#each fields as f (f.name)}
		<div class="line" role="radiogroup" aria-label={FIELD_LABELS[f.name]}>
			<span class="label">{FIELD_LABELS[f.name]}</span>
			{#each SIDES as s (s.side)}
				{@const text = f.name === 'cover' ? '' : valueText(f.name, f[s.side])}
				{@const gone = f.gone.includes(s.side)}
				<label class="choice" class:chosen={chosen(f) === s.side} class:gone>
					<input type="radio" class="sr-only" name="{f.name}-{seed}" value={s.side} checked={chosen(f) === s.side} disabled={gone}
						onchange={() => onpick(f.name, s.side)} aria-label={s.label} />
					<span class="side" aria-hidden="true">{s.label}</span>
					{#if f.name === 'cover' && gone}
						<span class="text-subtle italic">Old cover not kept</span>
					{:else if f.name === 'cover'}
						{#if !f[s.side]}
							<span class="text-subtle italic">No cover</span>
						{:else}
							<span class="block w-24"><Cover src={String(f[s.side])} alt="{s.label} cover" {title} {author} {seed} /></span>
						{/if}
					{:else if text}
						<span class={f.name === 'description' ? 'line-clamp-6' : ''}>{text}{gone ? '…' : ''}</span>
						{#if gone}<span class="source">Only the start was kept</span>{/if}
					{:else}
						<span class="text-subtle italic">Empty</span>
					{/if}
					{#if s.side === 'fetched' && many}<span class="source">{f.provider}</span>{/if}
				</label>
			{/each}
			{#if chosen(f) === 'other'}
				<p class="edited">Edited since, and kept unless you pick one: {valueText(f.name, f.now) || 'empty'}</p>
			{/if}
		</div>
	{/each}
</div>

<style>
	.heads,
	.line {
		display: grid;
		grid-template-columns: 6.5rem minmax(0, 1fr) minmax(0, 1fr);
		gap: 0 0.75rem;
	}
	.heads {
		padding-bottom: 0.35rem;
	}
	.heads .eyebrow {
		padding-left: 0.75rem;
	}
	.line {
		border-top: 1px solid var(--color-line);
		padding: 0.4rem 0;
		font-size: 0.875rem;
	}
	.label {
		padding-top: 0.45rem;
		color: var(--color-subtle);
	}
	.choice {
		border-left: 3px solid transparent;
		padding: 0.45rem 0.75rem;
		color: var(--color-muted);
		overflow-wrap: anywhere;
		cursor: pointer;
	}
	.choice:hover {
		background: var(--color-surface-2);
	}
	.choice.chosen {
		border-left-color: var(--color-accent);
		background: var(--color-accent-soft);
		color: var(--color-fg);
	}
	.choice.gone {
		cursor: default;
		background: none;
	}
	.source {
		display: block;
		margin-top: 0.15rem;
		font-size: 0.75rem;
		color: var(--color-subtle);
	}
	.choice:focus-within {
		outline: 2px solid var(--color-focus);
	}
	.side {
		display: none;
		font-size: 0.7rem;
		color: var(--color-subtle);
	}
	.edited {
		grid-column: 2 / -1;
		padding: 0.25rem 0.75rem 0;
		font-size: 0.8rem;
		color: var(--color-muted);
	}
	@media (max-width: 40rem) {
		.heads {
			display: none;
		}
		.line {
			grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
		}
		.label {
			grid-column: 1 / -1;
			padding: 0.2rem 0;
		}
		.side {
			display: block;
		}
		.edited {
			grid-column: 1 / -1;
		}
	}
</style>
