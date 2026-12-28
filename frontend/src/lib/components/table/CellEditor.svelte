<script lang="ts">
	// Inline editor for one books-table cell. Enter saves (Ctrl/Cmd+Enter for long text and
	// chip lists, where Enter adds a chip), Escape cancels.
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';
	import ValueSearch from '$lib/components/shelves/ValueSearch.svelte';
	import type { TableValue } from '$api';
	import type { ColumnSpec } from './columns';

	let {
		spec,
		value,
		id,
		onsave,
		oncancel
	}: {
		spec: ColumnSpec;
		value: TableValue;
		id: string;
		onsave: (value: TableValue) => void;
		oncancel: () => void;
	} = $props();

	// Seeded once from the cell's value when the editor opens.
	// svelte-ignore state_referenced_locally
	let text = $state(
		value === null || value === undefined
			? ''
			: spec.kind === 'rating'
				? String(Number(value) / 2)
				: spec.kind === 'date'
					? String(value).slice(0, 10)
					: Array.isArray(value)
						? value.join(', ')
						: String(value)
	);
	// svelte-ignore state_referenced_locally
	let list = $state<string[]>(Array.isArray(value) ? [...value] : []);
	// svelte-ignore state_referenced_locally
	let flag = $state<string>(value === null || value === undefined ? '' : value ? 'true' : 'false');

	function result(): TableValue {
		// bind:value on a number input yields a number (or null), not a string.
		const t = String(text ?? '').trim();
		switch (spec.kind) {
			case 'list':
				return list;
			case 'number':
			case 'int':
				return t === '' ? (spec.key === 'series_index' ? 1 : null) : Number(t);
			case 'rating':
				return t === '' || Number(t) === 0 ? null : Math.round(Number(t) * 2);
			case 'bool':
				return flag === '' ? null : flag === 'true';
			case 'date':
				return t || null;
			default:
				return text;
		}
	}

	function onkeydown(e: KeyboardEvent) {
		// Enter took a suggestion.
		if (e.defaultPrevented && spec.kind !== 'list') return;
		if (e.key === 'Escape') {
			e.preventDefault();
			e.stopPropagation();
			oncancel();
		} else if (e.key === 'Enter') {
			const needsModifier = spec.kind === 'longtext' || spec.kind === 'list';
			if (needsModifier && !(e.ctrlKey || e.metaKey)) return;
			e.preventDefault();
			// Let ChipsInput's blur commit a half-typed chip first.
			(document.activeElement as HTMLElement | null)?.blur?.();
			queueMicrotask(() => onsave(result()));
		}
	}

	function focus(node: HTMLElement) {
		const el = node.querySelector<HTMLElement>('input, textarea, select');
		el?.focus();
		if (el instanceof HTMLInputElement && el.type === 'text') el.select();
	}
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<!-- The suggestions hang below the buttons, so Save stays in reach. -->
<div class="cell-editor" data-suggest-anchor {onkeydown} use:focus>
	{#if spec.kind === 'list'}
		<ChipsInput bind:values={list} {id} placeholder={spec.key === 'languages' ? 'Add a language' : 'Type, then Enter'} suggest={spec.suggest} label={spec.label} separator={spec.key === 'authors' ? '&' : ','} />
	{:else if spec.kind === 'longtext'}
		<textarea {id} class="ns-input min-h-28 w-full text-sm" bind:value={text}></textarea>
	{:else if spec.kind === 'bool'}
		<select {id} class="ns-input w-full text-sm" bind:value={flag}>
			<option value="">—</option>
			<option value="true">Yes</option>
			<option value="false">No</option>
		</select>
	{:else if spec.kind === 'enum'}
		<select {id} class="ns-input w-full text-sm" bind:value={text}>
			<option value="">—</option>
			{#each spec.enumValues ?? [] as option (option)}<option value={option}>{option}</option>{/each}
		</select>
	{:else if spec.kind === 'date'}
		<input {id} type="date" class="ns-input w-full text-sm" bind:value={text} />
	{:else if spec.kind === 'number' || spec.kind === 'int' || spec.kind === 'rating'}
		<input
			{id}
			type="number"
			class="ns-input w-full text-sm"
			min="0"
			max={spec.kind === 'rating' ? 5 : undefined}
			step={spec.kind === 'int' ? 1 : spec.kind === 'rating' ? 0.5 : 0.01}
			bind:value={text}
		/>
	{:else if spec.suggest}
		<ValueSearch {id} class="ns-input w-full text-sm" field={spec.suggest} label={spec.label} operator="equal" placeholder="" enterSaves value={text} onchange={(v) => (text = v)} />
	{:else}
		<input {id} type="text" class="ns-input w-full text-sm" bind:value={text} />
	{/if}
	<div class="mt-1.5 flex items-center gap-1.5">
		<button type="button" class="ns-btn ns-btn-brass !min-h-7 !px-2.5 text-xs" onclick={() => onsave(result())}>Save</button>
		<button type="button" class="ns-btn !min-h-7 !px-2.5 text-xs" onclick={oncancel}>Cancel</button>
		<span class="ns-faint ml-auto hidden text-[0.7rem] sm:inline">
			{spec.kind === 'longtext' || spec.kind === 'list' ? 'Ctrl+Enter' : 'Enter'} saves · Esc cancels
		</span>
	</div>
</div>
