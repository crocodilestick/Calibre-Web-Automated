<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { shelves, type MagicShelf, type MagicShelfInput, type MagicShelfRuleGroup } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import IconPicker from '$lib/shelf-icons/IconPicker.svelte';
	import { iconLabel, loadEmoji, type EmojiData } from '$lib/shelf-icons/emoji';
	import { shelfIcon } from '$lib/shelf-icon';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import MagicShelfGuide from './MagicShelfGuide.svelte';
	import MagicShelfPreview from './MagicShelfPreview.svelte';
	import RuleGroup from './RuleGroup.svelte';
	import type { Recipe } from './recipes';
	import { cleanGroup, newGroup, normalizeGroup, registerCustomFields, validateGroup } from './rules';

	let {
		shelf = null,
		start = null,
		onsaved,
		oncancel
	}: {
		shelf?: MagicShelf | null;
		/** Rules a new shelf begins with. */
		start?: unknown;
		onsaved: (shelf: MagicShelf) => void; oncancel?: () => void;
	} = $props();

	// Seeded once from the shelf being edited; the form owns them from then on.
	const initial = untrack(() => shelf);
	let name = $state(initial?.name ?? '');
	let icon = $state(initial?.icon ?? '🪄');
	let isPublic = $state(initial?.is_public ?? false);
	let koboSync = $state(initial?.kobo_sync ?? false);
	// Prefilled from the stored rules when the API sends them (owner or admin) and this
	// editor can represent them; otherwise the current rules are kept unless replaced.
	// Custom column fields must be known before stored rules that use them are read.
	registerCustomFields(session.user?.custom_columns);
	const stored = normalizeGroup(initial ? initial.rules : untrack(() => start));
	const storedUnreadable = !!initial?.rules && !stored;
	let editRules = $state(!initial || !!stored);
	let rules = $state<MagicShelfRuleGroup>(stored ?? newGroup());
	let problem = $state('');
	const task = new Task();

	const mayPublish = $derived(session.can('edit_shelfs'));
	const features = $derived(session.user?.features);
	// Classic always showed the box; here it appears once Kobo sync is on (or the shelf already syncs).
	const showKobo = $derived(!!features?.kobo_sync || !!initial?.kobo_sync);
	let rulesEl = $state<HTMLElement>();
	let picking = $state(false);
	// Names for emoji come with the emoji list; fetch it up front only for a shelf that already has one.
	let emojiNames = $state<EmojiData | null>(null);
	$effect(() => {
		if (shelfIcon(icon).kind === 'emoji' && icon !== '🪄' && !emojiNames) loadEmoji().then((d) => (emojiNames = d));
	});

	function useRecipe(recipe: Recipe) {
		rules = recipe.rules();
		editRules = true;
		problem = '';
		if (!name.trim()) name = recipe.name;
		if (!icon.trim() || icon === '🪄') icon = recipe.icon;
		rulesEl?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		problem = '';
		if (!name.trim()) return void (problem = 'Give the shelf a name.');
		if (editRules) {
			problem = validateGroup(rules);
			if (problem) return;
		}
		const body: MagicShelfInput = { name: name.trim(), icon: icon.trim() || null };
		if (mayPublish && (!initial || isPublic !== initial.is_public)) body.is_public = isPublic;
		if (showKobo && (!initial || koboSync !== initial.kobo_sync)) body.kobo_sync = koboSync;
		if (editRules) body.rules = cleanGroup($state.snapshot(rules) as MagicShelfRuleGroup);
		const saved = await task.run(() =>
			initial ? shelves.magic.update(initial.id, body) : shelves.magic.create({ ...body, name: name.trim(), rules: body.rules! })
		);
		if (saved) onsaved(saved);
	}
</script>

<form class="space-y-6" onsubmit={submit}>
	{#if initial?.is_system}
		<Notice kind="info">A ready-made shelf CWA created for you. Change anything you like; you can hide it from your profile but not delete it.</Notice>
	{/if}

	<div class="grid grid-cols-1 gap-4 md:grid-cols-[minmax(0,1fr)_16rem]">
		<label class="block">
			<span class="mb-1.5 flex items-baseline justify-between">
				<span class="eyebrow">Name</span>
				<span class="text-[0.7rem] text-subtle tabular-nums">{name.length}/100</span>
			</span>
			<input class="input" bind:value={name} maxlength="100" required placeholder="Unread fantasy, Fresh arrivals, Comfort reads…" />
		</label>
		<div>
			<span class="eyebrow mb-1.5 block" id="icon-label">Icon</span>
			<button
				type="button"
				class="flex w-full items-center gap-3 rounded-xl border bg-surface py-1 pr-3 pl-1 text-left transition-colors hover:border-accent/60 {picking
					? 'border-accent/70'
					: 'border-line'}"
				aria-labelledby="icon-label icon-name"
				aria-expanded={picking}
				aria-controls="icon-picker-panel"
				onclick={() => (picking = !picking)}
			>
				<span class="grid size-8 shrink-0 place-items-center rounded-lg bg-surface-2">
					<MagicShelfIcon icon={icon} size={20} />
				</span>
				<span class="min-w-0 flex-1 truncate text-sm" id="icon-name">{iconLabel(icon, emojiNames)}</span>
				<span class="text-xs text-subtle">{picking ? 'Close' : 'Change'}</span>
				<Icon name="chevron_down" size={14} class="text-muted transition-transform {picking ? 'rotate-180' : ''}" />
			</button>
		</div>
	</div>
	{#if picking}
		<div class="-mt-2">
			<IconPicker bind:value={icon} onclose={() => (picking = false)} />
		</div>
	{/if}

	<div class="divide-y divide-line rounded-xl border border-line px-4">
		{#if mayPublish}
			<Toggle
				bind:checked={isPublic}
				label="Public"
				hint="Everyone sees this shelf, filled with the books they may see. People who can edit public shelves can change or delete it."
			/>
		{/if}
		{#if showKobo}
			<div>
				<Toggle bind:checked={koboSync} label="Sync to Kobo" hint="The shelf appears on your Kobo as a collection." />
				{#if koboSync && !features?.kobo_magic_shelves}
					<p class="-mt-1 pb-3 text-xs text-accent">
						Magic shelf sync is off for this server, so Kobo devices won’t see this yet.
						{#if session.can('admin')}<a class="underline" href="{base}/admin/kobo">Turn it on under Settings › Kobo</a>{:else}Ask an admin to turn it on.{/if}
					</p>
				{/if}
			</div>
		{/if}
		{#if !mayPublish && !showKobo}
			<p class="py-3 text-xs text-subtle">Private: only you can see this shelf.</p>
		{/if}
	</div>

	<div bind:this={rulesEl} class="scroll-mt-6">
		<span class="eyebrow mb-2 block">Rules</span>
		{#if initial && !editRules}
			<div class="rounded-xl border border-dashed border-line px-4 py-4 text-sm text-muted">
				{storedUnreadable
					? 'The current rules use options this editor can’t show; they are kept.'
					: 'The current rules are kept. Their details can’t be shown here.'}
				<button type="button" class="btn-outline mt-3 flex min-h-8 py-1 text-xs" onclick={() => (editRules = true)}>
					Replace rules…
				</button>
			</div>
		{:else}
			{#if initial && !stored}
				<p class="mb-2 text-xs text-subtle">
					Saving replaces the shelf's current rules with these.
					<button type="button" class="underline hover:text-fg" onclick={() => (editRules = false)}>Keep current rules</button>
				</p>
			{/if}
			<RuleGroup group={rules} />
			<div class="mt-3">
				<MagicShelfPreview {rules} shelfId={initial?.id} />
			</div>
		{/if}
	</div>

	{#if problem}<Notice kind="error">{problem}</Notice>{/if}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}

	<div class="flex flex-wrap gap-2">
		<button class="btn-primary" disabled={task.busy}>
			{task.busy ? 'Saving…' : initial ? 'Save changes' : 'Create magic shelf'}
		</button>
		{#if oncancel}<button type="button" class="btn-ghost" onclick={oncancel} disabled={task.busy}>Cancel</button>{/if}
	</div>
</form>

<div class="mt-10">
	<MagicShelfGuide onuse={useRecipe} />
</div>
