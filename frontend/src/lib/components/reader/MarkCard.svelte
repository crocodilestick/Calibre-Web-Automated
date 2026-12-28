<script lang="ts">
	// A highlight tapped in the book: its words and note, and for those that can be
	// changed here, its colour, its note and Delete.
	import { tick, untrack } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { quoteText } from '$lib/highlight-text';
	import { swatchOf, type HighlightColor } from '$lib/reader/highlights';
	import type { Mark } from '$lib/reader/marks';
	import Swatches from './Swatches.svelte';

	let {
		mark,
		writing = false,
		onTop = false,
		busy = false,
		oncolor,
		onnote,
		ondelete,
		onclose
	}: {
		mark: Mark;
		/** Open with the note ready to type. */
		writing?: boolean;
		/** At the top of the page, off a highlight near the bottom. */
		onTop?: boolean;
		busy?: boolean;
		oncolor: (color: HighlightColor) => void;
		/** Resolves to whether the note was saved. */
		onnote: (note: string) => Promise<boolean>;
		ondelete: () => void;
		onclose: () => void;
	} = $props();

	const MAX_NOTE = 65536;
	let editing = $state(untrack(() => writing));
	let draft = $state(untrack(() => mark.note ?? ''));
	let field = $state<HTMLTextAreaElement>();
	// A phone's keyboard covers the bottom of the page.
	const top = $derived(onTop || (editing && matchMedia('(pointer: coarse)').matches));

	$effect(() => {
		if (editing) field?.focus();
	});

	async function edit() {
		draft = mark.note ?? '';
		editing = true;
		await tick();
		field?.focus();
	}

	async function save() {
		if (await onnote(draft.trim())) editing = false;
	}

	function onkeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') {
			e.stopPropagation();
			editing = false;
		} else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
			e.preventDefault();
			save();
		}
	}
</script>

<div
	class="absolute {top ? 'top-3' : 'bottom-3'} left-1/2 z-20 w-[min(30rem,calc(100%-1.5rem))] -translate-x-1/2 rounded-2xl border border-line bg-surface p-4 text-fg shadow-card"
	role="dialog"
	aria-labelledby="mark-title"
>
	<p id="mark-title" class="mb-1 text-xs tracking-wide text-muted uppercase">Your highlight · {mark.source ?? 'KOReader'}</p>
	<blockquote class="thin-scroll max-h-32 overflow-y-auto text-sm whitespace-pre-line">{quoteText(mark.text)}</blockquote>
	{#if editing}
		<form
			class="mt-3"
			onsubmit={(e) => {
				e.preventDefault();
				save();
			}}
		>
			<textarea bind:this={field} bind:value={draft} {onkeydown} class="input resize-y" rows="3" maxlength={MAX_NOTE} aria-label="Note" placeholder="Your note"></textarea>
			<div class="mt-2 flex justify-end gap-2">
				<button type="button" class="btn-ghost text-sm" onclick={() => (editing = false)}>Cancel</button>
				<button type="submit" class="btn-primary text-sm" disabled={busy}>Save note</button>
			</div>
		</form>
	{:else}
		{#if mark.note}<p class="thin-scroll mt-2 max-h-32 overflow-y-auto border-t border-line pt-2 text-sm whitespace-pre-line italic">{mark.note}</p>{/if}
		<div class="mt-3 flex flex-wrap items-center justify-end gap-x-1 gap-y-2">
			{#if mark.editable}
				<div class="-ml-2 mr-auto flex" role="group" aria-label="Colour">
					<Swatches current={swatchOf(mark.color ?? 'yellow')} onpick={oncolor} disabled={busy} />
				</div>
				<button type="button" class="btn-ghost px-3 text-sm" onclick={edit}><Icon name="pencil" size={15} />{mark.note ? 'Edit note' : 'Add note'}</button>
				<button type="button" class="btn-ghost px-3 text-sm text-danger" disabled={busy} onclick={ondelete}>Delete</button>
			{/if}
			<button type="button" class="btn-ghost px-3 text-sm" onclick={onclose}>Close</button>
		</div>
	{/if}
</div>
