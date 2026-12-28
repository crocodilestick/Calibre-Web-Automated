<script lang="ts">
	import { goto, invalidate } from '$app/navigation';
	import { page } from '$app/state';
	import { cwaInfo } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import ActivityTab from '$lib/components/stats/ActivityTab.svelte';
	import ApiTab from '$lib/components/stats/ApiTab.svelte';
	import LibraryTab from '$lib/components/stats/LibraryTab.svelte';
	import MachineryTab from '$lib/components/stats/MachineryTab.svelte';
	import StatsHead from '$lib/components/stats/StatsHead.svelte';
	import StatsTip from '$lib/components/stats/StatsTip.svelte';
	import '$lib/components/stats/stats.css';
	import { withParams } from '$lib/paging';
	import { clearLedger, type View } from '$lib/stats/load';

	let { data } = $props();

	// The four spine tabs (merged design): reading room, library, API, machinery.
	const TABS: { id: View; tab: string; label: string; cloth: string }[] = [
		{ id: 'activity', tab: 'activity', label: 'Reading room', cloth: '#3d5a3b' },
		{ id: 'library', tab: 'library', label: 'Library', cloth: '#2f4f6b' },
		{ id: 'api', tab: 'api', label: 'API usage', cloth: '#6b3d5c' },
		{ id: 'machinery', tab: 'machinery', label: 'Machinery', cloth: '#7a5a22' }
	];
	const RANGES = [
		['7', '7 days'],
		['30', '30 days'],
		['90', '90 days'],
		['365', 'Year'],
		['all', 'All time']
	] as const;

	const custom = $derived(!!(data.range.start_date && data.range.end_date));
	const days = $derived(custom ? 'custom' : String(data.range.days ?? 30));
	const today = new Date().toISOString().slice(0, 10);
	let picking = $state(false);
	let startDate = $state('');
	let endDate = $state('');
	$effect.pre(() => {
		startDate = data.range.start_date ?? '';
		endDate = data.range.end_date ?? '';
	});
	const showDates = $derived(custom || picking);
	const rangeError = $derived(startDate && endDate && endDate < startDate ? 'The end date is before the start date.' : '');
	function pickCustom() {
		picking = !picking || custom;
		if (!startDate || !endDate) {
			const back = Number(data.range.days) || 30;
			endDate = today;
			startDate = new Date(Date.now() - (back - 1) * 86_400_000).toISOString().slice(0, 10);
		}
	}
	function pickDays(value: string) {
		picking = false;
		go({ days: value, start_date: null, end_date: null });
	}
	function applyDates(e: SubmitEvent) {
		e.preventDefault();
		if (!startDate || !endDate || rangeError) return;
		go({ start_date: startDate, end_date: endDate, days: null });
	}
	const href = (changes: Record<string, string | number | null>) => withParams(page.url, { page: null, ...changes });
	const go = (changes: Record<string, string | number | null>) => goto(href(changes), { keepFocus: true, noScroll: true });
	function refresh() {
		clearLedger();
		invalidate('admin:stats');
	}

	// On a phone the open spine can sit past the edge of the shelf; bring it into view.
	let tabsEl = $state<HTMLElement>();
	$effect(() => {
		void data.view;
		const el = tabsEl?.querySelector<HTMLElement>('[aria-current="page"]');
		if (tabsEl && el && (el.offsetLeft + el.offsetWidth > tabsEl.scrollLeft + tabsEl.clientWidth || el.offsetLeft < tabsEl.scrollLeft))
			tabsEl.scrollLeft = el.offsetLeft - 8;
	});

	const csvTab = $derived(data.summary.csv_tabs.includes(data.view) ? data.view : null);
	const users = $derived(data.view === 'activity' ? (data.tabData?.active_users ?? []) : []);
	const totalBooks = $derived(Number(data.summary.totals.total_books) || 0);
</script>

<svelte:head><title>CWA stats · Admin</title></svelte:head>

<StatsTip />

<div class="st">
	<div class="mb-5 flex items-end justify-between gap-4">
		<h1 class="font-serif text-4xl leading-none sm:text-5xl">CWA stats</h1>
		<button class="btn-ghost" onclick={refresh}>Refresh</button>
	</div>

	<StatsHead ledger={data.ledger} status={data.status} checkedAt={data.checkedAt} />

	<!-- The range and filters only change what the tabs show, so they sit on the tabs' shelf. -->
	<div class="shelf mb-6">
		<nav class="tabs" aria-label="Statistics" bind:this={tabsEl}>
			{#each TABS as t (t.id)}
				<a href={href({ tab: t.tab, user_id: t.id === 'activity' ? (data.range.user_id ?? null) : null })} style:--cloth={t.cloth} aria-current={t.id === data.view ? 'page' : undefined} data-sveltekit-noscroll>{t.label}</a>
			{/each}
		</nav>
		<div class="controls">
			<div class="seg" role="group" aria-label="Range">
				{#each RANGES as [v, label] (v)}
					<button type="button" aria-pressed={!showDates && days === v} onclick={() => pickDays(v)}>{label}</button>
				{/each}
				<button type="button" aria-pressed={showDates} onclick={pickCustom}>Dates…</button>
			</div>
			{#if users.length}
				<select class="input w-auto" aria-label="User" value={String(data.range.user_id ?? '')} onchange={(e) => go({ user_id: e.currentTarget.value || null })}>
					<option value="">Everyone</option>
					{#each users as u (u.id)}<option value={String(u.id)}>{u.name}</option>{/each}
					<option value="-1">Unknown users</option>
				</select>
			{/if}
			{#if csvTab}<a class="btn-ghost" href={cwaInfo.statsCsvUrl(csvTab, data.range)} download>CSV</a>{/if}
		</div>
		<div class="plank board"></div>
		{#if showDates}
			<form class="dates flex flex-wrap items-end justify-end gap-2" onsubmit={applyDates}>
				<label class="text-sm">From
					<input class="input mt-1 block" type="date" required max={endDate || today} bind:value={startDate} />
				</label>
				<label class="text-sm">To
					<input class="input mt-1 block" type="date" required min={startDate} max={today} bind:value={endDate} />
				</label>
				<button class="btn-primary" disabled={!startDate || !endDate || !!rangeError || (custom && startDate === data.range.start_date && endDate === data.range.end_date)}>Apply</button>
				{#if rangeError}<p class="w-full text-right text-sm text-danger" role="alert">{rangeError}</p>{/if}
			</form>
		{/if}
	</div>

	{#if data.tabError}
		<Notice kind="error">{data.tabError}</Notice>
	{:else}
		<div class="st-grid mb-10">
			{#if data.view === 'machinery'}
				<MachineryTab data={data.tabData} range={data.range} log={data.log} history={data.history} allHistory={data.allHistory} />
			{:else if !data.tabData}
				<p class="st-empty col-span-12">No data.</p>
			{:else if data.view === 'activity'}
				<ActivityTab data={data.tabData} range={data.range} />
			{:else if data.view === 'library'}
				<LibraryTab data={data.tabData} range={data.range} {totalBooks} />
			{:else}
				<ApiTab data={data.tabData} />
			{/if}
		</div>
	{/if}
</div>

<style>
	.shelf {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		grid-template-areas: 'tabs' 'board' 'controls' 'dates';
		row-gap: 0;
	}
	.tabs {
		grid-area: tabs;
	}
	.board {
		grid-area: board;
	}
	.controls {
		grid-area: controls;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
		margin-top: 0.75rem;
	}
	.dates {
		grid-area: dates;
		margin-top: 0.75rem;
	}
	@container (min-width: 900px) {
		.shelf {
			grid-template-columns: auto minmax(0, 1fr);
			grid-template-areas: 'tabs controls' 'board board' 'dates dates';
		}
		.controls {
			justify-content: flex-end;
			align-self: end;
			margin: 0 0 8px;
		}
	}
	.seg {
		display: flex;
		max-width: 100%;
		overflow-x: auto;
		scrollbar-width: none;
		padding: 3px;
		border: 1px solid var(--color-line);
		border-radius: 10px;
		background: var(--color-surface);
	}
	.seg button {
		flex: none;
		min-height: 36px;
		padding: 6px 11px;
		border-radius: 7px;
		font-size: 0.875rem;
		color: var(--color-fg);
	}
	.seg button:hover {
		color: var(--color-accent);
	}
	.seg button[aria-pressed='true'] {
		background: var(--color-surface-3);
		color: var(--color-accent);
	}
	/* Tabs as book spines standing on a plank; the open one stands taller. */
	.tabs {
		display: flex;
		align-items: end;
		gap: 4px;
		overflow-x: auto;
		padding: 0 2px;
		scrollbar-width: none;
	}
	.tabs a {
		flex: none;
		display: flex;
		align-items: center;
		height: 48px;
		padding: 10px 18px 8px;
		border-radius: 3px 3px 1px 1px;
		color: #f6edd6;
		font: 400 1.2rem var(--font-serif);
		background:
			linear-gradient(90deg, rgb(0 0 0 / 0.32), rgb(255 255 255 / 0.1) 22%, rgb(255 255 255 / 0.02) 55%, rgb(0 0 0 / 0.28)),
			var(--cloth);
		box-shadow:
			inset 0 7px 0 -4px rgb(255 255 255 / 0.12),
			inset 0 -9px 0 -5px rgb(0 0 0 / 0.25),
			2px 0 3px rgb(0 0 0 / 0.35);
		transition: height 0.2s;
	}
	.tabs a:hover {
		height: 54px;
	}
	.tabs a[aria-current='page'] {
		height: 60px;
		box-shadow:
			inset 0 3px 0 var(--color-accent),
			2px 0 3px rgb(0 0 0 / 0.35);
	}
	@media (prefers-reduced-motion: reduce) {
		.tabs a {
			transition: none;
		}
	}
</style>
