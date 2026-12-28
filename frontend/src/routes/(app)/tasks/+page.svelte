<script lang="ts">
	import { base } from '$app/paths';
	import { ApiError, TASK_STAT, tasks, taskMessageParts, type BookDownload, type TaskItem } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import SourceDownloads from '$lib/components/downloads/SourceDownloads.svelte';
	import { DOWNLOADS_LISTED } from '$lib/downloads';
	import { hiddenTasks } from '$lib/state/hidden-tasks.svelte';
	import { session } from '$lib/state/session.svelte';
	import { downloadRow, filterRows, searchRows, sortRows, taskRow, TASK_SORTS, type TaskFilter, type TaskSort } from '$lib/task-list';

	let { data } = $props();

	let items = $state<TaskItem[]>([]);
	// Take the load's list (first visit and every re-navigation here).
	$effect.pre(() => {
		items = data.items;
	});
	let requests = $state<BookDownload[]>([]);
	$effect.pre(() => {
		requests = data.requests;
	});
	let error = $state('');
	let refreshing = $state(false);
	let checkedAt = $state(new Date());

	const running = $derived(items.some(tasks.isActive));

	const FILTERS: { value: TaskFilter; label: string }[] = [
		{ value: 'all', label: 'All' },
		{ value: 'active', label: 'In progress' },
		{ value: 'done', label: 'Done' },
		{ value: 'failed', label: 'Failed' },
		{ value: 'hidden', label: 'Hidden' }
	];
	/** Downloads listed before "Show more". */
	const FIRST = 30;

	$effect.pre(() => {
		if (session.user) hiddenTasks.load(session.user.id);
	});

	let query = $state('');
	let filter = $state<TaskFilter>('all');
	let user = $state('');
	let sort = $state<TaskSort>('newest');
	let showAll = $state(false);

	const downloadRows = $derived(requests.map(downloadRow));
	// Newest first: the worker list is in queue order.
	const taskRows = $derived(items.map(taskRow).reverse());
	const total = $derived(downloadRows.length + taskRows.length);
	const users = $derived([...new Set([...downloadRows, ...taskRows].map((r) => r.user))].sort((a, b) => a.localeCompare(b)));

	const foundDownloads = $derived(searchRows(downloadRows, query, user));
	const foundTasks = $derived(searchRows(taskRows, query, user));
	const count = (f: TaskFilter) =>
		filterRows(foundDownloads, f, hiddenTasks.keys).length + filterRows(foundTasks, f, hiddenTasks.keys).length;
	const hiddenCount = $derived(count('hidden'));

	const shownDownloads = $derived(sortRows(filterRows(foundDownloads, filter, hiddenTasks.keys), sort));
	const shownTasks = $derived(sortRows(filterRows(foundTasks, filter, hiddenTasks.keys), sort));
	const listedDownloads = $derived(showAll ? shownDownloads : shownDownloads.slice(0, FIRST));
	const nothing = $derived(!shownDownloads.length && !shownTasks.length);
	/** What the button above the list hides, or puts back in the Hidden view. */
	const bulk = $derived([...shownDownloads, ...shownTasks].filter((r) => filter === 'hidden' || r.progress !== 'active'));

	// The last thing hidden, offered back for a few seconds.
	let undo = $state.raw<{ keys: string[]; text: string } | null>(null);
	$effect(() => {
		if (!undo) return;
		const timer = setTimeout(() => (undo = null), 8_000);
		return () => clearTimeout(timer);
	});

	function hide(rows: { key: string; title: string }[]) {
		const keys = rows.map((r) => r.key);
		hiddenTasks.hide(keys);
		undo = { keys, text: rows.length === 1 ? `Hid “${rows[0].title}”` : `Hid ${rows.length} rows` };
	}

	function putBack(rows: { key: string }[]) {
		hiddenTasks.show(rows.map((r) => r.key));
		undo = null;
		if (filter === 'hidden' && !count('hidden')) filter = 'all';
	}

	function reset() {
		query = '';
		user = '';
		filter = 'all';
	}

	let downloads = $state<SourceDownloads>();

	async function refresh() {
		if (refreshing) return;
		refreshing = true;
		try {
			items = await tasks.list();
			error = '';
			checkedAt = new Date();
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'Could not reach the server.';
		} finally {
			refreshing = false;
		}
	}

	// Poll every 3 s while anything is waiting or running; stop once all settle.
	// A failed refresh keeps polling (slower), so a blip recovers on its own.
	$effect(() => {
		if (!running) return;
		const timer = setInterval(refresh, error ? 10_000 : 3_000);
		return () => clearInterval(timer);
	});

	function tone(stat: number) {
		if (stat === TASK_STAT.failed) return 'text-danger';
		if (stat === TASK_STAT.finished) return 'text-accent';
		if (stat === TASK_STAT.started) return 'text-fg';
		return 'text-subtle';
	}

	function kind(task: TaskItem) {
		return task.taskMessage.split(':')[0];
	}

	function detail(task: TaskItem) {
		const i = task.taskMessage.indexOf(':');
		return i === -1 ? '' : task.taskMessage.slice(i + 1).trim();
	}

	const time = (d: Date) => d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
</script>

<svelte:head><title>Tasks · CWA</title></svelte:head>

<div class="mx-auto max-w-4xl">
	<header class="mb-8 flex flex-wrap items-end justify-between gap-4">
		<div>
			<p class="eyebrow">Behind the desk</p>
			<h1 class="font-serif text-4xl sm:text-5xl">Your <span class="text-accent italic">tasks</span></h1>
			<p class="mt-2 text-sm text-muted">
				Conversions, eReader emails and uploads queued in the background.
				{#if session.can('admin')}As an administrator you see everyone's.{/if}
			</p>
		</div>
		<div class="flex items-center gap-3 text-sm text-subtle">
			<span class="inline-flex items-center gap-2" aria-live="polite">
				{#if running}
					<span class="size-2 shrink-0 animate-pulse rounded-full bg-accent" aria-hidden="true"></span><span>Live · {time(checkedAt)}</span>
				{:else}
					Checked {time(checkedAt)}
				{/if}
			</span>
			<button class="btn-outline" onclick={() => Promise.all([refresh(), downloads?.refresh()])} disabled={refreshing}>{refreshing ? 'Checking…' : 'Refresh'}</button>
		</div>
	</header>

	{#if error}
		<p class="mb-6 flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
			<Icon name="alert" size={16} class="mt-0.5 shrink-0" />
			<span>Couldn't refresh the task list: {error}{items.length ? ' Showing the last known state.' : ''}</span>
		</p>
	{/if}

	{#snippet hideButton(row: { key: string; title: string })}
		{#if filter === 'hidden'}
			<button type="button" class="btn-outline shrink-0 self-start" aria-label="Put back {row.title}" onclick={() => putBack([row])}>Put back</button>
		{:else}
			<button
				type="button"
				class="-mt-2 -mr-2 grid size-10 shrink-0 place-items-center rounded-full text-subtle transition-colors hover:bg-surface-2 hover:text-fg"
				aria-label="Hide {row.title}"
				title="Hide from this list"
				onclick={() => hide([row])}
			>
				<Icon name="x" size={16} />
			</button>
		{/if}
	{/snippet}

	{#if total}
		<div class="mb-8 flex flex-col gap-3" role="search" aria-label="Tasks">
			<div class="flex flex-wrap items-center gap-3">
				<label class="relative block w-full sm:w-auto sm:flex-1">
					<span class="sr-only">Search tasks</span>
					<Icon name="search" size={16} class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle" />
					<input class="input pl-9" type="search" placeholder="Title, author, source or error" autocomplete="off" spellcheck="false" bind:value={query} />
				</label>
				{#if users.length > 1}
					<select class="input w-auto max-w-44 min-w-0 flex-1 py-1.5 pr-8 sm:flex-none" aria-label="Whose tasks" bind:value={user}>
						<option value="">Everyone</option>
						{#each users as name (name)}<option value={name}>{name}</option>{/each}
					</select>
				{/if}
				<select class="input w-auto min-w-0 flex-1 py-1.5 pr-8 sm:flex-none" aria-label="Sort" bind:value={sort}>
					{#each TASK_SORTS as option (option.value)}<option value={option.value}>{option.label}</option>{/each}
				</select>
			</div>
			<div class="flex flex-wrap items-center gap-2">
				<div class="flex flex-wrap gap-2" role="group" aria-label="Show">
					{#each FILTERS as f (f.value)}
						{#if f.value !== 'hidden' || hiddenCount || filter === 'hidden'}
							<button
								type="button"
								class="chip min-h-9 px-3 text-sm {filter === f.value ? 'border-accent bg-accent/10 text-accent' : ''}"
								aria-pressed={filter === f.value}
								onclick={() => (filter = f.value)}
							>
								{f.label} <span class="ml-1.5 text-xs text-subtle tabular-nums">{count(f.value)}</span>
							</button>
						{/if}
					{/each}
				</div>
				{#if bulk.length}
					<button type="button" class="btn-ghost ml-auto text-muted" onclick={() => (filter === 'hidden' ? putBack(bulk) : hide(bulk))}>
						{filter === 'hidden' ? `Put back all ${bulk.length}` : filter === 'failed' ? `Hide ${bulk.length} failed` : `Hide ${bulk.length} finished`}
					</button>
				{/if}
			</div>
		</div>
	{/if}

	{#if requests.length}
		<!-- stays mounted while nothing in it matches: it also keeps the downloads up to date -->
		<section class="mb-10" class:hidden={!shownDownloads.length} aria-labelledby="requests-heading">
			<div class="mb-2 flex flex-wrap items-baseline justify-between gap-3">
				<h2 id="requests-heading" class="font-serif text-2xl">Book downloads</h2>
				{#if session.user?.features?.download_sources}
					<a class="text-sm text-accent hover:underline" href="{base}/search/sources">Find more in download sources</a>
				{/if}
			</div>
			<SourceDownloads bind:this={downloads} bind:items={requests} shown={listedDownloads.map((r) => r.item)} everyone={session.can('admin')} limit={DOWNLOADS_LISTED}>
				{#snippet action(d)}{@render hideButton(downloadRow(d))}{/snippet}
			</SourceDownloads>
			{#if listedDownloads.length < shownDownloads.length}
				<button type="button" class="btn-outline mt-4" onclick={() => (showAll = true)}>Show {shownDownloads.length - listedDownloads.length} more</button>
			{/if}
		</section>
		{#if shownTasks.length}<h2 class="mb-2 font-serif text-2xl">Background tasks</h2>{/if}
	{/if}

	{#if total && nothing}
		<div class="flex flex-col items-center gap-4 rounded-xl border border-dashed border-line px-6 py-16 text-center">
			{#if query.trim() || user || filter !== 'all'}
				<p class="font-serif text-xl text-muted italic">Nothing matches.</p>
				<button type="button" class="btn-outline" onclick={reset}>Show everything</button>
			{:else}
				<p class="font-serif text-xl text-muted italic">All clear. {hiddenCount} hidden.</p>
				<button type="button" class="btn-outline" onclick={() => (filter = 'hidden')}>Show hidden</button>
			{/if}
		</div>
	{:else if !total}
		<div class="flex flex-col items-center gap-4 py-16 text-center">
			<div class="flex items-end gap-[3px]" aria-hidden="true">
				<span class="h-14 w-4 rounded-t-[3px] bg-surface-3"></span>
				<span class="h-20 w-5 rounded-t-[3px] bg-surface-2"></span>
				<span class="h-16 w-3.5 rounded-t-[3px] bg-surface-3"></span>
			</div>
			<div class="plank h-3 w-40"></div>
			<h2 class="font-serif text-2xl">Nothing on the desk</h2>
			<p class="max-w-sm text-sm text-muted">
				When you send a book to your eReader, convert a format or upload files, the work shows up here.
			</p>
			<a class="btn-outline" href="{base}/">Back to the stacks</a>
		</div>
	{:else if shownTasks.length}
		<ul class="flex flex-col divide-y divide-line border-y border-line">
			{#each shownTasks as row (row.key)}
				{@const task = row.item}
				{@const pct = tasks.percent(task)}
				{@const active = tasks.isActive(task)}
				<li class="flex gap-3 py-4">
					<div class="flex min-w-0 flex-1 flex-col gap-2">
						<div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
							<p class="min-w-0 font-medium break-words">
								{kind(task)}
								{#if detail(task)}<span class="font-normal text-muted"> ·
										{#each taskMessageParts(detail(task)) as part, i (i)}{#if part.bookId}<a class="text-fg underline-offset-2 hover:underline" href="{base}/book/{part.bookId}">{part.text}</a>{:else}{part.text}{/if}{/each}{#if task.recipient}<span class="text-subtle"> → {task.recipient}</span>{/if}</span>{/if}
							</p>
							<span class="text-sm font-semibold {tone(task.stat)}">{task.status}</span>
						</div>
						<div
							class="h-1.5 overflow-hidden rounded-full bg-surface-2"
							role="progressbar"
							aria-valuemin="0"
							aria-valuemax="100"
							aria-valuenow={pct}
							aria-label="{kind(task)} progress"
						>
							<div
								class="h-full rounded-full transition-[width] duration-500 {task.stat === TASK_STAT.failed ? 'bg-danger' : 'bg-accent'} {active && !pct ? 'animate-pulse' : ''}"
								style="width:{task.stat === TASK_STAT.finished ? 100 : active && !pct ? 8 : pct}%"
							></div>
						</div>
						<div class="flex flex-wrap gap-x-4 gap-y-1 text-xs text-subtle tabular-nums">
							<span>{task.progress}</span>
							{#if task.starttime}<span>Started {task.starttime}</span>{/if}
							{#if task.runtime}<span>Ran {task.runtime}</span>{/if}
							{#if session.can('admin')}<span>by {task.user}</span>{/if}
						</div>
						{#if task.error}<p class="text-sm break-words text-danger">{task.error}</p>{/if}
					</div>
					{@render hideButton(row)}
				</li>
			{/each}
		</ul>
	{/if}

	<div class="pointer-events-none sticky bottom-4 z-20 mt-6 flex justify-center" role="status">
		{#if undo}
			<p class="pointer-events-auto flex max-w-full items-center gap-3 rounded-full border border-line bg-surface py-1.5 pr-2 pl-5 text-sm shadow-card">
				<span class="truncate">{undo.text}</span>
				<button type="button" class="btn-ghost shrink-0 text-accent" onclick={() => putBack(undo?.keys.map((key) => ({ key })) ?? [])}>Undo</button>
			</p>
		{/if}
	</div>
</div>
