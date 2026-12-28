<script lang="ts">
	// The "Edit one by one" strip on the edit page: where you are in the queue and the
	// buttons that move through it. Lives inside the edit page's .ns scope.
	import { editQueue } from '$lib/state/edit-queue.svelte';

	let {
		dirty,
		saving,
		onnext,
		onskip,
		onback,
		onend
	}: {
		dirty: boolean;
		saving: boolean;
		/** Save (when there are changes) and move on. */
		onnext: () => void;
		onskip: () => void;
		onback: () => void;
		onend: () => void;
	} = $props();

	const position = $derived(editQueue.index + 1);
	const ticks = $derived(editQueue.total <= 40);
	const nextLabel = $derived(
		saving ? 'Saving…' : editQueue.isLast ? (dirty ? 'Save & finish' : 'Finish') : dirty ? 'Save & next' : 'Next'
	);
</script>

<section
	class="queue sticky top-0 z-20 -mx-4 mb-6 border-b border-[var(--ns-line)] px-4 py-3 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8"
	aria-label="Edit queue"
>
	<div class="flex flex-wrap items-center gap-x-5 gap-y-3">
		<div class="flex items-baseline gap-2">
			<span class="ns-eyebrow">Editing one by one</span>
			<span class="ns-title text-3xl text-[var(--ns-brass)]" aria-live="polite">{position}</span>
			<span class="ns-muted text-sm">of {editQueue.total}</span>
		</div>

		<div class="order-last w-full sm:order-none sm:w-auto sm:min-w-40 sm:flex-1" aria-hidden="true">
			{#if ticks}
				<ol class="flex gap-1">
					{#each editQueue.ids as id, i (id)}
						{@const outcome = editQueue.outcomes[id]}
						<li
							class="h-2 flex-1 rounded-full {i === editQueue.index
								? 'bg-[var(--ns-ink)]'
								: outcome === 'saved'
									? 'bg-[var(--ns-brass)]'
									: outcome === 'skipped'
										? 'bg-[var(--ns-ink-3)]'
										: 'bg-[var(--ns-line)]'}"
						></li>
					{/each}
				</ol>
			{:else}
				<div class="h-2 overflow-hidden rounded-full bg-[var(--ns-line)]">
					<div class="h-full bg-[var(--ns-brass)] transition-[width]" style="width:{(editQueue.index / editQueue.total) * 100}%"></div>
				</div>
			{/if}
		</div>

		<div class="ml-auto flex flex-wrap items-center gap-2">
			<button type="button" class="ns-btn text-sm" onclick={onback} disabled={saving || editQueue.index === 0}>Back</button>
			<button type="button" class="ns-btn text-sm" onclick={onskip} disabled={saving} title="Leave this book as it is and open the next one">
				{editQueue.isLast ? 'Skip & finish' : 'Skip'}
			</button>
			<button
				type="button"
				class="ns-btn ns-btn-brass text-sm"
				onclick={onnext}
				disabled={saving}
				title="{dirty ? 'Save this book and' : ''} {editQueue.isLast ? 'finish the queue' : 'open the next one'} (Ctrl+Enter)"
			>
				{nextLabel}
			</button>
			<button type="button" class="ns-btn text-sm" onclick={onend} disabled={saving} title="Stop here; books not reached stay as they are">
				End queue
			</button>
		</div>
	</div>
</section>

<style>
	.queue {
		background: color-mix(in srgb, var(--ns-ground) 92%, transparent);
		backdrop-filter: blur(8px);
	}
</style>
