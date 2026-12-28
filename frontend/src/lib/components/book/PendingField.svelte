<script lang="ts">
	// One field of the book edit form. While it holds an unsaved change it gets a thicker
	// brass outline, a spark tracing round it (unless effects are off), a dot on its label
	// and the old value with Undo. On save it settles with a small flash (landDelay set).
	import type { Snippet } from 'svelte';

	let {
		pending,
		was,
		onundo,
		effects = true,
		landDelay = null,
		phase = 0,
		block = false,
		class: cls = '',
		label,
		children
	}: {
		pending: boolean;
		was: string;
		onundo: () => void;
		/** false when the user turned preview effects off: outline and Undo only. */
		effects?: boolean;
		/** Seconds to wait before the save flash; null when not landing. */
		landDelay?: number | null;
		/** Start the spark at a different point per field so they don't move in step. */
		phase?: number;
		/** A group of controls (identifiers, stars) rather than one input. */
		block?: boolean;
		class?: string;
		label?: Snippet;
		children: Snippet;
	} = $props();
</script>

<div
	class="pf {cls}"
	class:is-pending={pending}
	class:pf-fx={effects}
	class:is-landing={effects && landDelay !== null}
	style:--pf-delay="{landDelay ?? 0}s"
	style:--pf-phase="{-phase}s"
>
	{@render label?.()}
	<div class="pf-box" class:pf-block={block}>
		{@render children()}
		{#if effects}
			<span class="pf-trace" aria-hidden="true"></span>
			<span class="pf-flash" aria-hidden="true"></span>
		{/if}
	</div>
	{#if pending}
		<p class="pf-was">
			<span>Was</span>
			<s>{was}</s>
			<button type="button" onclick={onundo}>Undo</button>
		</p>
	{/if}
</div>
