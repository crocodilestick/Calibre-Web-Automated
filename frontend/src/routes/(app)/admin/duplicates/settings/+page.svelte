<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import RankList from '$lib/components/admin/RankList.svelte';
	import CwaNumber from '$lib/components/admin/cwa/CwaNumber.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaSelect from '$lib/components/admin/cwa/CwaSelect.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';
	import {
		CRON_PRESETS, DUPLICATE_CRITERIA, RESOLVE_STRATEGIES, SCAN_FREQUENCIES, priorityOrder, rankPriorities
	} from '$lib/cwa-settings';

	let { data } = $props();
	const form = new CwaForm(untrack(() => data.settings));

	const scanOff = $derived(!form.bool('duplicate_scan_enabled'));
	const resolveOff = $derived(!form.bool('duplicate_auto_resolve_enabled'));
	const cronError = $derived(form.errors.duplicate_scan_cron);
	const formatOrder = $derived(priorityOrder(form.values.duplicate_format_priority));
	const formatPriority = $derived((form.values.duplicate_format_priority ?? {}) as Record<string, number>);
	const cronUnsaved = $derived('duplicate_scan_cron' in form.changes(['duplicate_scan_cron']));
</script>

<svelte:head><title>Duplicate settings · Admin</title></svelte:head>

<SubTabs tabs={[{ href: '/admin/duplicates/settings', label: 'Settings' }, { href: '/admin/duplicates', label: 'Review' }]} />

<CwaSection {form} title="Detection" description="What counts as a duplicate"
	keys={['duplicate_detection_enabled', ...DUPLICATE_CRITERIA.map((c) => c.key)]}>
	<CwaToggle {form} key="duplicate_detection_enabled" label="Duplicate detection" hint="When off, no scans run, nothing is resolved and no notifications are shown." />

	<fieldset class="mt-5">
		<legend class="text-sm">Match on<WikiHelp label="Match on" /></legend>
		<p class="mb-2 text-xs text-subtle">Books must match every selected field to count as duplicates. Title and author are the recommended core: without both, CWA never resolves duplicates automatically.</p>
		<div class="flex flex-wrap gap-1.5">
			{#each DUPLICATE_CRITERIA as c (c.key)}
				<button type="button" class="chip {form.bool(c.key) ? 'border-accent bg-accent-soft text-accent' : ''}" title={c.hint}
					aria-pressed={form.bool(c.key)} onclick={() => form.set(c.key, !form.bool(c.key))}>{c.label}</button>
			{/each}
		</div>
		{#if !DUPLICATE_CRITERIA.some((c) => form.bool(c.key))}<p class="mt-1 text-xs text-danger">Select at least one field.</p>{/if}
	</fieldset>
</CwaSection>

<CwaSection {form} title="Scanning and notifications" description="When CWA looks for duplicates. Scans run in the background and never block the app"
	keys={['duplicate_scan_enabled', 'duplicate_scan_frequency', 'duplicate_scan_debounce_seconds', 'duplicate_scan_cron', 'duplicate_notifications_enabled']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<div class="sm:col-span-2">
			<CwaToggle {form} key="duplicate_scan_enabled" label="Automatic scans" hint="Scan after imports and on the schedule below." />
		</div>
		<CwaSelect {form} key="duplicate_scan_frequency" label="After import" options={SCAN_FREQUENCIES} hint="Manual only turns off after-import scans but keeps the schedule." disabled={scanOff} />
		<CwaNumber {form} key="duplicate_scan_debounce_seconds" label="Wait after the last import" hint="Then start a background scan." disabled={scanOff} />
		<div class="sm:col-span-2">
			<label class="block text-sm" for="duplicate_scan_cron">Scheduled scans (cron)<WikiHelp label="Scheduled scans (cron)" /></label>
			<div class="mt-1 flex flex-wrap items-center gap-2">
				<input id="duplicate_scan_cron" class="input w-48 font-mono" placeholder="0 3 * * *" name="duplicate_scan_cron"
					aria-invalid={!!cronError} value={form.str('duplicate_scan_cron')} disabled={scanOff}
					oninput={(e) => form.set('duplicate_scan_cron', e.currentTarget.value)} />
				{#each CRON_PRESETS as p (p.value)}
					<button type="button" class="chip {form.str('duplicate_scan_cron') === p.value ? 'border-accent bg-accent-soft text-accent' : ''}"
						disabled={scanOff} onclick={() => form.set('duplicate_scan_cron', p.value)}>{p.label}</button>
				{/each}
			</div>
			{#if cronError}
				<p class="mt-1 text-xs text-danger">{cronError}</p>
			{:else}
				<p class="mt-1 text-xs text-subtle">
					minute hour day month weekday, in server time{form.tz ? ` (${form.tz})` : ''}. Blank turns scheduled scans off.
					{#if form.saved.next_duplicate_scan_run && !cronUnsaved}Next scan {new Date(form.saved.next_duplicate_scan_run).toLocaleString()}.{/if}
				</p>
			{/if}
		</div>
		<div class="sm:col-span-2">
			<CwaToggle {form} key="duplicate_notifications_enabled" label="Duplicate notifications" hint="Admins see the number of unresolved groups beside Duplicates in the sidebar." />
		</div>
	</div>
</CwaSection>

<CwaSection {form} title="Resolve automatically" description="Keep one book per group, and back up and delete the rest"
	keys={['duplicate_auto_resolve_enabled', 'duplicate_auto_resolve_strategy', 'duplicate_auto_resolve_cooldown_minutes', 'duplicate_format_priority', 'duplicate_rank_converted_as_source']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<div class="sm:col-span-2">
			<CwaToggle {form} key="duplicate_auto_resolve_enabled" label="Resolve duplicates automatically" hint="After an import or a full scan. Deleted copies are backed up to /config/processed_books/duplicate_resolutions/; shelves, progress and highlights move to the copy that stays." />
		</div>
		{#if !resolveOff}
			<p class="rounded-md border border-danger/60 bg-danger/10 px-3 py-2 text-xs text-danger sm:col-span-2">
				This deletes books without asking. It leaves groups alone that somebody marked “Not a duplicate”, matches it isn’t sure of, and books you just edited; those wait on the Review tab.
			</p>
		{/if}
		<CwaSelect {form} key="duplicate_auto_resolve_strategy" label="Which copy to keep" options={RESOLVE_STRATEGIES} />
		<CwaNumber {form} key="duplicate_auto_resolve_cooldown_minutes" label="Cooldown between resolutions" hint="Prevents rapid-fire deletions during batch imports. 0 turns it off." disabled={resolveOff} />
	</div>

	<div class="mt-6 max-w-xl">
		<p class="text-sm">Format priority<WikiHelp label="Format priority" /></p>
		<p class="mb-2 text-xs text-subtle">Used by “Keep highest quality format”, here and on the Review tab: the copy with the higher-ranked format is kept. Drag or use the arrows to rank.</p>
		{#if formatOrder.length}
			<RankList name="format" order={formatOrder} top="Kept first" bottom="Deleted first"
				labels={Object.fromEntries(formatOrder.map((f) => [f, f.toUpperCase()]))}
				onchange={(o) => form.set('duplicate_format_priority', rankPriorities(o))}>
				{#snippet trailing(id)}
					<span class="shrink-0 rounded-full border border-line px-2 py-0.5 font-mono text-xs text-muted tabular-nums" title="Priority score">{formatPriority[id]}</span>
				{/snippet}
			</RankList>
		{:else}
			<Notice kind="error">No format priorities stored yet. Press “Use defaults” on this section, then save.</Notice>
		{/if}
		<div class="mt-5">
			<CwaToggle {form} key="duplicate_rank_converted_as_source" label="Rank converted formats as their source"
				hint="A format CWA converted on import ranks as the format it came from, so a native EPUB is kept over one made from a MOBI. Only books imported since CWA started recording conversions." />
		</div>
	</div>
</CwaSection>
