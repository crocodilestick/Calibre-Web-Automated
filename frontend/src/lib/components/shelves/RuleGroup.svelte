<script lang="ts">
	import type { MagicShelfRule, MagicShelfRuleGroup } from '$api';
	// `group` is a $state proxy owned by the form; edits mutate it in place.
	import Icon from '$lib/components/Icon.svelte';
	import RuleGroup from './RuleGroup.svelte';
	import ValueMany from './ValueMany.svelte';
	import ValueSearch from './ValueSearch.svelte';
	import ValueSelect from './ValueSelect.svelte';
	import { page } from '$app/state';
	import { session } from '$lib/state/session.svelte';
	import { FIELDS, FIELD_BY_ID, OPERATOR_LABELS, isExact, isGroup, needsValue, newGroup, newRule, registerCustomFields, takesList, valueFor } from './rules';

	let {
		group,
		depth = 0,
		onremove
	}: { group: MagicShelfRuleGroup; depth?: number; onremove?: () => void } = $props();
	// Fields that need a server feature (e.g. calibre 9 page counts) are hidden without it.
	// Custom columns come after the built-in fields (#974).
	const offered = $derived([
		...FIELDS.filter((f) => !f.needsFeature || session.user?.features?.[f.needsFeature]),
		...registerCustomFields(session.user?.custom_columns)
	]);

	// Shelf rule choices: the user's own and public shelves, as the sidebar lists them.
	const shelfChoices = $derived(
		((page.data.shelves ?? []) as { id: number; name: string; is_public: boolean; is_owner: boolean }[]).map((s) => ({
			value: s.id,
			label: s.is_public && !s.is_owner ? `${s.name} (public)` : s.name
		}))
	);
	const choicesFor = (id: string, fallback: { value: number; label: string }[] = []) =>
		id === 'shelf' ? shelfChoices : fallback;

	function setField(rule: MagicShelfRule, id: string) {
		const fresh = newRule(id);
		if (id === 'shelf') fresh.value = shelfChoices[0]?.value ?? null;
		Object.assign(rule, fresh);
	}

	function setOperator(rule: MagicShelfRule, op: string) {
		rule.value = valueFor(rule, op);
		rule.operator = op;
	}

	function removeAt(i: number) {
		group.rules.splice(i, 1);
	}
</script>

<div
	class="rounded-xl border border-line p-3 sm:p-4 {depth ? 'border-dashed bg-surface-2/40' : 'bg-surface'}"
	role="group"
	aria-label={depth ? 'Rule group' : 'Rules'}
>
	<div class="mb-3 flex flex-wrap items-center gap-2 text-sm">
		<span class="text-muted">Match</span>
		<div class="inline-flex overflow-hidden rounded-full border border-line" role="radiogroup" aria-label="Combine rules with">
			{#each ['AND', 'OR'] as const as c (c)}
				<button
					type="button"
					role="radio"
					aria-checked={group.condition === c}
					class="px-3 py-1 text-xs font-medium tracking-wide {group.condition === c
						? 'bg-accent text-accent-fg'
						: 'text-muted hover:text-fg'}"
					onclick={() => (group.condition = c)}>{c === 'AND' ? 'all' : 'any'}</button
				>
			{/each}
		</div>
		<span class="text-muted">of these</span>
		{#if onremove}
			<button type="button" class="btn-ghost ml-auto min-h-8 px-2 text-xs text-danger" onclick={onremove}>
				<Icon name="x" size={14} /> Remove group
			</button>
		{/if}
	</div>

	<ul class="space-y-2">
		{#each group.rules as rule, i (i)}
			<li>
				{#if isGroup(rule)}
					<RuleGroup group={rule} depth={depth + 1} onremove={() => removeAt(i)} />
				{:else}
					{@const f = FIELD_BY_ID.get(rule.id) ?? FIELDS[0]}
					<div class="flex flex-wrap items-start gap-2 rounded-lg bg-surface-2 p-2">
						<select
							class="input w-auto min-w-0 flex-1 basis-32"
							aria-label="Field"
							value={rule.id}
							onchange={(e) => setField(rule, e.currentTarget.value)}
						>
							{#each offered.includes(f) ? offered : [...offered, f] as opt (opt.id)}<option value={opt.id}>{opt.label}</option>{/each}
						</select>
						<select
							class="input w-auto min-w-0 flex-1 basis-32"
							aria-label="Operator"
							value={rule.operator}
							onchange={(e) => setOperator(rule, e.currentTarget.value)}
						>
							{#each f.operators.includes(rule.operator) ? f.operators : [...f.operators, rule.operator] as op (op)}<option value={op}>{OPERATOR_LABELS[op] ?? op}</option>{/each}
						</select>
						{#if needsValue(rule.operator)}
							<div class="min-w-0 flex-[2] basis-40">
								{#if f.kind === 'choice'}
									<select
										class="input"
										aria-label="Value"
										value={String(rule.value)}
										onchange={(e) => (rule.value = Number(e.currentTarget.value))}
									>
										{#each choicesFor(f.id, f.choices) as c (c.value)}<option value={String(c.value)}>{c.label}</option>{/each}
									</select>
								{:else if takesList(f, rule.operator)}
									{#key f.id}
										<ValueMany
											field={f.id}
											label={f.label}
											fixed={Array.isArray(f.values) ? f.values : undefined}
											free={f.values === 'search'}
											values={Array.isArray(rule.value) ? rule.value : []}
											onchange={(v) => (rule.value = v)}
										/>
									{/key}
								{:else if f.values === 'search'}
									{#key f.id}
										<ValueSearch
											field={f.id}
											label={f.label}
											operator={rule.operator}
											value={String(rule.value ?? '')}
											onchange={(v) => (rule.value = v)}
										/>
									{/key}
								{:else if f.values && isExact(rule.operator)}
									{#key f.id}
										<ValueSelect
											field={f.id}
											fixed={Array.isArray(f.values) ? f.values : undefined}
											value={String(rule.value ?? '')}
											onchange={(v) => (rule.value = v)}
										/>
									{/key}
								{:else}
									<input
										class="input"
										aria-label="Value"
										inputmode={f.kind === 'number' ? 'decimal' : undefined}
										placeholder={f.placeholder ?? ''}
										value={rule.value ?? ''}
										oninput={(e) => (rule.value = e.currentTarget.value)}
									/>
								{/if}
								{#if f.hint}<span class="mt-1 block text-xs text-subtle">{f.hint}</span>{/if}
							</div>
						{/if}
						<button
							type="button"
							class="btn-ghost min-h-10 shrink-0 px-2.5"
							aria-label="Remove rule"
							title="Remove rule"
							disabled={group.rules.length === 1 && depth === 0}
							onclick={() => removeAt(i)}
						>
							<Icon name="x" size={16} />
						</button>
					</div>
				{/if}
			</li>
		{/each}
	</ul>

	<div class="mt-3 flex flex-wrap gap-2">
		<button type="button" class="btn-outline min-h-8 py-1 text-xs" onclick={() => group.rules.push(newRule())}>
			+ Rule
		</button>
		{#if depth < 3}
			<button type="button" class="btn-outline min-h-8 py-1 text-xs" onclick={() => group.rules.push(newGroup())}>
				+ Group
			</button>
		{/if}
	</div>
</div>
