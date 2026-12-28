<script lang="ts">
	// The input for one custom column on the book edit page (lib/book/custom-columns.ts).
	import type { EditableColumn } from '$api';
	import type { ColumnInput } from '$lib/book/custom-columns';
	import ValueSearch from '$lib/components/shelves/ValueSearch.svelte';
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';

	let {
		column,
		id,
		value = $bindable(),
		dirty = false,
		error = false
	}: {
		column: EditableColumn;
		id: string;
		value: ColumnInput;
		dirty?: boolean;
		error?: boolean;
	} = $props();

	const halves = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => String(n / 2));
	const options = $derived(
		column.datatype === 'bool'
			? [{ value: 'true', label: 'Yes' }, { value: 'false', label: 'No' }]
			: column.datatype === 'rating'
				? halves.map((n) => ({ value: n, label: `${n} ★` }))
				: column.datatype === 'enumeration'
					? (column.enum_values ?? []).map((v) => ({ value: v, label: v }))
					: null
	);
	const cls = $derived(`ns-input ${dirty ? 'is-dirty' : ''} ${error ? 'is-error' : ''}`);
</script>

{#if Array.isArray(value)}
	<ChipsInput {id} bind:values={value} suggest="cc_{column.id}" label={column.label} {dirty} />
{:else if options}
	<select {id} class={cls} bind:value>
		<option value="">—</option>
		<!-- A value the column no longer offers must not look empty. -->
		{#if value && !options.some((o) => o.value === value)}<option {value}>{value}</option>{/if}
		{#each options as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
	</select>
{:else if column.datatype === 'comments'}
	<textarea {id} rows="4" class="{cls} font-serif leading-relaxed" bind:value></textarea>
{:else if column.datatype === 'datetime'}
	<input {id} type="date" class="{cls} [color-scheme:dark]" bind:value />
{:else if column.datatype === 'text'}
	<ValueSearch {id} class={cls} field="cc_{column.id}" label={column.label} operator="equal" placeholder="" {value} onchange={(v) => (value = v)} />
{:else}
	<input {id} class={cls} inputmode="decimal" bind:value />
{/if}
