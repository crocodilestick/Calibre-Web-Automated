<script lang="ts">
	// "Edit selected": the same changes applied to every selected book (POST /table/bulk).
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';
	import ValueSearch from '$lib/components/shelves/ValueSearch.svelte';
	import { ApiError, table, type TableBulkResult, type TableValue } from '$api';
	import type { ColumnSpec } from './columns';

	let {
		specs,
		selected,
		onapplied,
		onclose
	}: {
		specs: ColumnSpec[];
		selected: number[];
		onapplied: (result: TableBulkResult) => void;
		onclose: () => void;
	} = $props();

	interface Change {
		key: string;
		text: string;
		list: string[];
		/** List fields: add to each book's values (true) or replace them. */
		append: boolean;
	}

	let changes = $state<Change[]>([]);
	let picking = $state('');
	let busy = $state(false);
	let message = $state('');

	const specOf = (key: string) => specs.find((s) => s.key === key)!;
	const available = $derived(specs.filter((s) => !s.readonly && !changes.some((c) => c.key === s.key)));

	function add() {
		if (!picking) return;
		// Adding is the safe default for tags and the like; authors are usually replaced.
		changes = [...changes, { key: picking, text: '', list: [], append: picking !== 'authors' }];
		picking = '';
	}

	function value(c: Change): TableValue {
		const spec = specOf(c.key);
		const t = String(c.text ?? '').trim();
		switch (spec.kind) {
			case 'list':
				return c.list;
			case 'number':
			case 'int':
				return t === '' ? null : Number(t);
			case 'rating':
				return t === '' || Number(t) === 0 ? null : Math.round(Number(t) * 2);
			case 'bool':
				return t === '' ? null : t === 'true';
			case 'date':
				return t || null;
			default:
				return c.text;
		}
	}

	async function apply() {
		if (!changes.length || !selected.length || busy) return;
		busy = true;
		message = '';
		try {
			const body = Object.fromEntries(changes.map((c) => [c.key, value(c)]));
			const append = changes.filter((c) => c.append && specOf(c.key).kind === 'list').map((c) => c.key);
			const result = await table.bulkEdit(selected, body, append);
			onapplied(result);
			if (result.failed.length)
				message = `Updated ${result.ok.length}; ${result.failed.length} failed: ${result.failed.map((f) => `#${f.id} ${f.message}`).join('; ')}`;
		} catch (e) {
			message = e instanceof ApiError ? e.message : 'Could not reach the server.';
		} finally {
			busy = false;
		}
	}
</script>

<section class="ns-shelf mb-5 p-4 sm:p-5" aria-label="Edit selected books">
	<div class="mb-3 flex flex-wrap items-baseline justify-between gap-2">
		<h2 class="ns-title text-2xl">Edit {selected.length} selected</h2>
		<button type="button" class="ns-btn !min-h-8 text-sm" onclick={onclose}>Close</button>
	</div>
	<p class="ns-muted mb-4 text-sm">Each field you add is set on every selected book; list fields can add to what each book has instead. Leave a value empty to clear it.</p>

	<div class="flex flex-col gap-3">
		{#each changes as change, i (change.key)}
			{@const spec = specOf(change.key)}
			<div class="grid grid-cols-1 gap-1.5 sm:grid-cols-[9rem_1fr_auto] sm:items-start">
				<label class="ns-label pt-2" for="bulk-{change.key}">{spec.label}</label>
				{#if spec.kind === 'list'}
					<div class="min-w-0">
						<ChipsInput bind:values={changes[i].list} id="bulk-{change.key}" suggest={spec.suggest} label={spec.label} separator={spec.key === 'authors' ? '&' : ','} placeholder={spec.key === 'languages' ? 'Add a language' : 'Type, then Enter'} />
						<div class="mt-1.5 flex gap-3 text-xs" role="radiogroup" aria-label="{spec.label}: add or replace">
							<label class="flex items-center gap-1"><input type="radio" name="mode-{change.key}" checked={changes[i].append} onchange={() => (changes[i].append = true)} /> Add to each book's {spec.label.toLowerCase()}</label>
							<label class="flex items-center gap-1"><input type="radio" name="mode-{change.key}" checked={!changes[i].append} onchange={() => (changes[i].append = false)} /> Replace</label>
						</div>
					</div>
				{:else if spec.kind === 'longtext'}
					<textarea id="bulk-{change.key}" class="ns-input min-h-20 text-sm" bind:value={changes[i].text}></textarea>
				{:else if spec.kind === 'bool'}
					<select id="bulk-{change.key}" class="ns-input text-sm" bind:value={changes[i].text}>
						<option value="">—</option><option value="true">Yes</option><option value="false">No</option>
					</select>
				{:else if spec.kind === 'enum'}
					<select id="bulk-{change.key}" class="ns-input text-sm" bind:value={changes[i].text}>
						<option value="">—</option>
						{#each spec.enumValues ?? [] as option (option)}<option value={option}>{option}</option>{/each}
					</select>
				{:else if spec.kind === 'date'}
					<input id="bulk-{change.key}" type="date" class="ns-input text-sm" bind:value={changes[i].text} />
				{:else if spec.kind === 'number' || spec.kind === 'int' || spec.kind === 'rating'}
					<input id="bulk-{change.key}" type="number" min="0" step={spec.kind === 'rating' ? 0.5 : 0.01} class="ns-input text-sm" bind:value={changes[i].text} placeholder={spec.kind === 'rating' ? 'Stars, 0–5' : ''} />
				{:else if spec.suggest}
					<ValueSearch id="bulk-{change.key}" class="ns-input text-sm" field={spec.suggest} label={spec.label} operator="equal" placeholder="" value={changes[i].text} onchange={(v) => (changes[i].text = v)} />
				{:else}
					<input id="bulk-{change.key}" type="text" class="ns-input text-sm" bind:value={changes[i].text} />
				{/if}
				<button type="button" class="ns-btn !min-h-9 text-sm" aria-label="Remove {spec.label}" onclick={() => (changes = changes.filter((c) => c.key !== change.key))}>×</button>
			</div>
		{/each}
	</div>

	<div class="mt-4 flex flex-wrap items-center gap-2">
		<select class="ns-input !w-auto text-sm" bind:value={picking} aria-label="Field to change">
			<option value="">Add a field…</option>
			{#each available as spec (spec.key)}<option value={spec.key}>{spec.label}</option>{/each}
		</select>
		<button type="button" class="ns-btn text-sm" onclick={add} disabled={!picking}>Add</button>
		<button type="button" class="ns-btn ns-btn-brass ml-auto text-sm" onclick={apply} disabled={busy || !changes.length || !selected.length}>
			{busy ? 'Applying…' : `Apply to ${selected.length} book${selected.length === 1 ? '' : 's'}`}
		</button>
	</div>
	{#if message}
		<p class="mt-3 text-sm" style:color="var(--ns-danger)" role="status">{message}</p>
	{/if}
</section>
