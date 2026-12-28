<script lang="ts">
	import type { Snippet } from 'svelte';

	// A modal question in front of a destructive action. Open it with `open = true`;
	// onconfirm runs on the confirm button and the dialog closes itself.
	let {
		open = $bindable(false),
		title,
		confirmLabel = 'Confirm',
		danger = false,
		disabled = false,
		onconfirm,
		children
	}: {
		open?: boolean;
		title: string;
		confirmLabel?: string;
		danger?: boolean;
		disabled?: boolean;
		onconfirm: () => void;
		children?: Snippet;
	} = $props();

	let dialog = $state<HTMLDialogElement>();

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) dialog.showModal();
		else if (!open && dialog.open) dialog.close();
	});
</script>

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	class="m-auto w-[min(28rem,calc(100vw-2rem))] rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
>
	<div class="p-5">
		<h2 class="font-serif text-xl">{title}</h2>
		{#if children}<div class="mt-2 text-sm text-muted">{@render children()}</div>{/if}
		<div class="mt-5 flex flex-wrap justify-end gap-2">
			<button class="btn-ghost" onclick={() => (open = false)}>Cancel</button>
			<button
				{disabled}
				class={danger ? 'btn-outline border-danger text-danger' : 'btn-primary'}
				onclick={() => {
					open = false;
					onconfirm();
				}}>{confirmLabel}</button
			>
		</div>
	</div>
</dialog>
