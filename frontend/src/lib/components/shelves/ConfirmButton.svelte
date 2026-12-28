<script lang="ts">
	import type { Snippet } from 'svelte';

	/** A two-step destructive button: the first press asks, the second runs `onconfirm`. */
	let {
		onconfirm,
		busy = false,
		question = 'Are you sure?',
		confirmLabel = 'Yes, delete',
		children
	}: {
		onconfirm: () => void;
		busy?: boolean;
		question?: string;
		confirmLabel?: string;
		children: Snippet;
	} = $props();

	let asking = $state(false);
	const danger = 'btn border border-danger/60 text-danger hover:bg-danger/10';
</script>

{#if asking}
	<span class="inline-flex flex-wrap items-center gap-2" role="alertdialog" aria-label={question}>
		<span class="text-sm text-danger">{question}</span>
		<button type="button" class={danger} disabled={busy} onclick={onconfirm}>
			{busy ? 'Working…' : confirmLabel}
		</button>
		<button type="button" class="btn-ghost" disabled={busy} onclick={() => (asking = false)}>Cancel</button>
	</span>
{:else}
	<button type="button" class={danger} onclick={() => (asking = true)}>{@render children()}</button>
{/if}
