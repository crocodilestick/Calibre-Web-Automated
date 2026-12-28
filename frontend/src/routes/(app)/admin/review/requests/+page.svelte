<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, sources, type BookDownload } from '$api';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import UpcomingBooks from '$lib/components/downloads/UpcomingBooks.svelte';
	import SourceDownloads from '$lib/components/downloads/SourceDownloads.svelte';
	import { requestName } from '$lib/downloads';
	import { session } from '$lib/state/session.svelte';
	import FilePicker from '$lib/components/downloads/FilePicker.svelte';
	import LinkBookDialog from '$lib/components/downloads/LinkBookDialog.svelte';
	import { colorsFor } from '$lib/spines';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();

	let handled = $state<BookDownload[]>([]);
	$effect.pre(() => {
		handled = data.handled;
	});

	const task = new Task();
	let declining = $state(false);
	let picked = $state<BookDownload | null>(null);
	let reason = $state('');

	const name = requestName;
	const canSearch = $derived(!!session.user?.features?.download_sources);
	const searchFor = (d: BookDownload) => `${base}/search/sources?${new URLSearchParams({ q: [d.title, ...d.authors].join(' ') })}`;

	async function decide(call: () => Promise<BookDownload>, done: string) {
		await task.run(call, done);
		// Also after an error: someone else may have decided first.
		await invalidate('admin:requests');
		reviewQueue.refresh();
	}
	/** The request whose file the admin has to choose, and why. */
	let choosing = $state<BookDownload | null>(null);
	let choosingWhy = $state('');
	let choosingOpen = $state(false);
	let fileId = $state('');
	async function send(d: BookDownload, file?: string) {
		try {
			return await sources.approve(d.id, file);
		} catch (e) {
			if (e instanceof ApiError && e.code === 'pick_file') {
				choosing = d;
				choosingWhy = e.message;
				fileId = '';
				choosingOpen = true;
			}
			throw e;
		}
	}
	const approve = (d: BookDownload, file?: string) => decide(() => send(d, file), d.upcoming ? `Approved “${name(d)}”. CWA adds it when it’s out.` : `Approved “${name(d)}”. ${d.source?.name} is fetching it.`);
	function askDecline(d: BookDownload) {
		picked = d;
		reason = '';
		declining = true;
	}
	function decline() {
		const d = picked;
		if (d) decide(() => sources.decline(d.id, reason.trim()), `Declined “${name(d)}”.`);
	}

	let linking = $state<BookDownload | null>(null);
	const link = (d: BookDownload, bookId: number) => decide(() => sources.link(d.id, bookId), `“${name(d)}” is done.`);

	const when = (iso: string) =>
		new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
</script>

<svelte:head><title>Requests · Review · Admin</title></svelte:head>

<Section title="Waiting for your OK" description={data.approval || data.waiting.items.length ? 'Nothing here is downloaded until you approve it' : ''}>
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if data.waiting.items.length}
		<ul class="divide-y divide-line border-y border-line" aria-label="Waiting requests">
			{#each data.waiting.items as d (d.id)}
				{@const [spine] = colorsFor(d.item_id || String(d.id), d.title)}
				<li class="flex flex-wrap items-center gap-x-4 gap-y-3 py-4">
					<span class="h-12 w-2 shrink-0 rounded-[2px]" style="background:{spine}" aria-hidden="true"></span>
					<div class="min-w-0 flex-1 basis-56">
						<p class="break-words">
							<span class="font-serif text-lg leading-tight">{name(d)}</span>
							{#if d.authors.length}<span class="text-sm text-muted"> · {d.authors.join(', ')}</span>{/if}
						</p>
						<p class="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-subtle tabular-nums">
							<span>{d.user.name} asked {when(d.created_at)}</span>
							{#if d.kind === 'audiobooks'}<span>Audiobook</span>{/if}
							{#if d.source}
								<span>from {d.source.name}</span>
							{:else if d.upcoming}
								<span>to add when it’s out</span>
							{:else}
								<span>by title</span>
								{#if canSearch}<a class="text-accent hover:underline" href={searchFor(d)}>Search sources</a>{/if}
								<a class="text-accent hover:underline" href="{base}/upload">Upload it</a>
							{/if}
							{#if d.in_library}<a class="text-accent hover:underline" href="{base}/book/{d.in_library}">Looks like a book you already have</a>{/if}
						</p>
						{#if d.note}<p class="mt-1 text-sm break-words text-muted">“{d.note}”</p>{/if}
					</div>
					<div class="flex gap-2">
						<button class="btn-ghost" disabled={task.busy} aria-label="Decline {name(d)}" onclick={() => askDecline(d)}>Decline</button>
						{#if d.source || d.upcoming}
							<button class="btn-primary" disabled={task.busy} aria-label="Approve {name(d)}" onclick={() => approve(d)}>Approve</button>
						{:else}
							<button class="btn-outline" disabled={task.busy} aria-label="Pick the book for {name(d)}" onclick={() => (linking = d)}>Pick the book</button>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
		{#if data.waiting.total > data.waiting.items.length}
			<p class="mt-3 text-sm text-muted">Showing the newest {data.waiting.items.length} of {data.waiting.total}.</p>
		{/if}
	{:else if data.approval}
		<p class="text-sm text-muted">No requests are waiting.</p>
	{:else}
		<p class="text-sm text-muted">
			Requests download right away. To approve them first, turn on <strong class="font-semibold">Approve requests before they download</strong>
			in <a class="text-accent hover:underline" href="{base}/admin/integrations">Settings › Integrations</a>.
		</p>
	{/if}
</Section>

<UpcomingBooks items={data.upcoming} />

<Section title="Recent requests" description="Everyone's requests, newest first">
	{#if handled.length}
		<SourceDownloads bind:items={handled} everyone waiting={false} limit={30} compact />
	{:else}
		<p class="text-sm text-subtle">No requests yet.</p>
	{/if}
</Section>

{#if linking}
	<LinkBookDialog request={linking} onpick={link} onclose={() => (linking = null)} />
{/if}

<ConfirmDialog bind:open={choosingOpen} title="Choose the file for “{choosing ? name(choosing) : ''}”" confirmLabel="Approve this file"
	disabled={!fileId} onconfirm={() => choosing && approve(choosing, fileId)}>
	{#if choosing?.source && choosingOpen}
		<p class="mb-3">{choosingWhy}. Choose one yourself:</p>
		<FilePicker source={choosing.source.id} book={choosing} bind:chosen={fileId} />
	{/if}
</ConfirmDialog>

<ConfirmDialog bind:open={declining} title="Decline “{picked ? name(picked) : ''}”?" confirmLabel="Decline" danger onconfirm={decline}>
	<label class="block"
		>Reason (optional). {picked?.user.name} sees it beside the request.
		<input class="input mt-2" bind:value={reason} maxlength="300" />
	</label>
</ConfirmDialog>
