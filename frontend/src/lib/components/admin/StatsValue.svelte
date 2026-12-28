<script lang="ts">
	import { humanize } from '$lib/task.svelte';
	import StatsValue from './StatsValue.svelte';

	// Renders one stats dataset whatever its shape: rows of objects or tuples as a table,
	// objects as a definition list, scalars as text. Long tables are cut at `limit` rows.
	let { value, depth = 0, limit = 25 }: { value: unknown; depth?: number; limit?: number } = $props();

	const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);
	const scalar = (v: unknown) =>
		v === null || v === undefined || v === ''
			? '—'
			: typeof v === 'boolean'
				? v ? 'Yes' : 'No'
				: typeof v === 'number'
					? Number.isInteger(v) ? v.toLocaleString() : v.toFixed(2)
					: String(v);

	const rows = $derived(Array.isArray(value) ? value : []);
	const objectRows = $derived(rows.length > 0 && rows.every(isObj));
	const tupleRows = $derived(rows.length > 0 && rows.every(Array.isArray));
	const columns = $derived(
		objectRows ? [...new Set(rows.flatMap((r) => Object.keys(r as Record<string, unknown>)))] : []
	);
</script>

{#if Array.isArray(value)}
	{#if !rows.length}
		<p class="text-sm text-subtle">No data for this range.</p>
	{:else if objectRows || tupleRows}
		<div class="max-w-full overflow-x-auto">
			<table class="w-full text-left text-sm">
				{#if objectRows}
					<thead>
						<tr class="border-b border-line text-xs text-subtle">
							{#each columns as c (c)}<th class="py-1.5 pr-4 font-medium">{humanize(c)}</th>{/each}
						</tr>
					</thead>
				{/if}
				<tbody>
					{#each rows.slice(0, limit) as r, i (i)}
						<tr class="border-b border-line/50">
							{#if objectRows}
								{#each columns as c (c)}
									{@const cell = (r as Record<string, unknown>)[c]}
									<td class="py-1.5 pr-4 align-top tabular-nums">{#if isObj(cell) || Array.isArray(cell)}<StatsValue value={cell} depth={depth + 1} limit={5} />{:else}{scalar(cell)}{/if}</td>
								{/each}
							{:else}
								{#each r as unknown[] as cell, j (j)}<td class="py-1.5 pr-4 tabular-nums">{scalar(cell)}</td>{/each}
							{/if}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		{#if rows.length > limit}<p class="mt-1 text-xs text-subtle">{rows.length - limit} more rows not shown.</p>{/if}
	{:else}
		<p class="text-sm">{rows.map(scalar).join(', ')}</p>
	{/if}
{:else if isObj(value)}
	{#if depth > 2}
		<code class="text-xs break-all text-muted">{JSON.stringify(value)}</code>
	{:else}
		<dl class="grid grid-cols-1 gap-x-6 gap-y-1 text-sm {depth === 0 ? 'sm:grid-cols-2' : ''}">
			{#each Object.entries(value) as [k, v] (k)}
				<div class="flex min-w-0 flex-wrap justify-between gap-x-3 border-b border-line/50 py-1">
					<dt class="text-muted">{humanize(k)}</dt>
					<dd class="min-w-0 tabular-nums">{#if isObj(v) || Array.isArray(v)}<StatsValue value={v} depth={depth + 1} limit={10} />{:else}{scalar(v)}{/if}</dd>
				</div>
			{/each}
		</dl>
	{/if}
{:else}
	<p class="text-sm">{scalar(value)}</p>
{/if}
