<script lang="ts">
	import { base } from '$app/paths';
	import { dateLocale } from '$lib/i18n';
	import { invalidate } from '$app/navigation';
	import { ApiError, stories, type Story } from '$api';
	import LibraryPicker from '$lib/components/LibraryPicker.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';

	let { data } = $props();

	const say = (e: unknown) => (e instanceof ApiError ? e.message : 'Could not reach the server.');

	let into = $state<number[]>();
	let link = $state('');
	let adding = $state(false);
	let error = $state('');

	async function add(event: SubmitEvent) {
		event.preventDefault();
		if (adding || !link.trim()) return;
		adding = true;
		error = '';
		try {
			await stories.add(link.trim(), into);
			link = '';
			await invalidate('app:stories');
		} catch (e) {
			error = say(e);
		} finally {
			adding = false;
		}
	}

	/** Errors that another try can't change. */
	const HOPELESS = ['unknown_site', 'not_a_story', 'already_followed'];
	let working = $state<number | null>(null);
	let listError = $state('');
	let stopping = $state<Story | null>(null);
	let confirmStop = $state(false);

	async function change(s: Story, call: () => Promise<unknown>) {
		working = s.id;
		listError = '';
		try {
			await call();
		} catch (e) {
			listError = say(e);
		}
		await invalidate('app:stories');
		working = null;
	}

	// Follow a download as it goes; quiet otherwise.
	const moving = $derived(data.list.items.some((s) => s.busy || s.state === 'importing'));
	$effect(() => {
		if (!moving) return;
		const timer = setInterval(() => {
			if (!document.hidden) invalidate('app:stories');
		}, 2500);
		return () => clearInterval(timer);
	});

	const relative = new Intl.RelativeTimeFormat(dateLocale, { numeric: 'auto' });
	function when(iso: string) {
		const minutes = Math.round((new Date(iso).getTime() - Date.now()) / 60_000);
		if (minutes === 0) return 'just now';
		if (Math.abs(minutes) < 60) return relative.format(minutes, 'minute');
		if (Math.abs(minutes) < 36 * 60) return relative.format(Math.round(minutes / 60), 'hour');
		return relative.format(Math.round(minutes / 1440), 'day');
	}

	function status(s: Story) {
		if (s.busy) {
			if (s.progress) return `Downloading, ${Math.round(s.progress * 100)}%`;
			return s.book_id ? 'Looking for new chapters, this can take a minute…' : 'Reading the site, this can take a minute…';
		}
		if (s.state === 'importing') return 'On its way into the library';
		if (s.state === 'waiting') return 'Waiting to be downloaded';
		if (s.state === 'paused') return 'Paused';
		if (s.state === 'failed') return 'Not downloaded';
		if (!s.checked_at) return 'Following';
		const checked = `Checked ${when(s.checked_at)}`;
		if (s.error) return checked;
		// Both are set to the same moment when a check brought chapters.
		return `${checked}, ${s.updated_at && s.updated_at >= s.checked_at ? 'new chapters downloaded' : 'no new chapters'}`;
	}
</script>

<svelte:head><title>Web stories · CWA</title></svelte:head>

<PageHeader heading="Web *stories.*" subtitle="Paste the link to a story that is published online. It joins the library as a book. CWA looks for new chapters every day, or once a week when the story is complete, and adds them to that book." />

{#if !data.list.worker}
	<Notice kind="error">The background worker isn't running, so nothing downloads right now.</Notice>
{/if}

<section class="mb-12 max-w-3xl" aria-label="Add a story">
	<form class="flex flex-wrap items-center gap-2" onsubmit={add}>
		<input type="text" inputmode="url" autocapitalize="off" autocomplete="off" spellcheck="false" bind:value={link} class="input min-w-60 flex-1" maxlength="2000"
			placeholder="https://archiveofourown.org/works/…" aria-label="Link to a story" />
		<button class="btn-primary" type="submit" disabled={adding || !link.trim()}>{adding ? 'Adding…' : 'Follow'}</button>
	</form>
	<div class="mt-4"><LibraryPicker bind:value={into} disabled={adding} /></div>
	{#if error}<div class="mt-4"><Notice kind="error">{error}</Notice></div>{/if}
	<p class="mt-2 text-xs text-subtle">
		FanFicFare knows more than 100 sites, among them Archive of Our Own. Some, such as Royal Road, turn programs away. Long stories can
		take hours, because sites ask programs to read slowly.
	</p>
</section>

<section aria-labelledby="followed">
	<h2 id="followed" class="eyebrow mb-2">Followed</h2>
	{#if listError}<Notice kind="error">{listError}</Notice>{/if}
	{#if data.list.items.length}
		<ul class="max-w-3xl divide-y divide-line border-y border-line" aria-label="Followed stories">
			{#each data.list.items as s (s.id)}
				<li class="flex flex-wrap items-start gap-x-4 gap-y-3 py-4">
					<div class="min-w-0 flex-1 basis-60">
						<h3 class="font-serif text-xl leading-tight break-words">
							{#if s.book_id}<a class="hover:text-accent" href="{base}/book/{s.book_id}">{s.title || s.url}</a>{:else}{s.title || s.url}{/if}
						</h3>
						{#if s.authors}<p class="text-sm break-words text-muted">{s.authors}</p>{/if}
						<p class="mt-1 text-sm tabular-nums {s.busy ? 'text-accent' : 'text-subtle'}" aria-live="polite">{status(s)}</p>
						{#if s.error}<p class="mt-1 text-sm break-words text-danger">{s.error}.</p>{/if}
						<p class="mt-1 text-xs text-subtle">
							{#if s.chapters}{s.chapters} chapter{s.chapters === 1 ? '' : 's'}{s.finished ? ', complete' : ''}{' · '}{/if}
							{#if s.updated_at}last download {when(s.updated_at)}{' · '}{/if}
							<a class="underline" href={s.url} target="_blank" rel="noopener noreferrer">{s.site || 'site'}</a>
							{#if !s.mine && s.added_by}{' · '}added by {s.added_by}{/if}
						</p>
					</div>
					<div class="flex flex-wrap gap-2">
						{#if !s.busy && s.error_code === 'adult'}
							<button class="btn-primary" disabled={working === s.id} onclick={() => change(s, () => stories.check(s.id, true))}>I'm an adult, download it</button>
						{:else if !s.busy && ((s.state === 'failed' && !HOPELESS.includes(s.error_code ?? '')) || s.state === 'following')}
							<button class="btn-outline" disabled={working === s.id} aria-label="{s.state === 'failed' ? 'Try again' : 'Check now'}: {s.title || s.url}"
								onclick={() => change(s, () => stories.check(s.id))}>{s.state === 'failed' ? 'Try again' : 'Check now'}</button>
						{/if}
						{#if s.state === 'following' || s.state === 'paused'}
							<button class="btn-ghost" disabled={working === s.id} aria-label="{s.state === 'paused' ? 'Resume' : 'Pause'} {s.title}"
								onclick={() => change(s, () => stories.pause(s.id, s.state !== 'paused'))}>{s.state === 'paused' ? 'Resume' : 'Pause'}</button>
						{/if}
						<button class="btn-ghost" disabled={working === s.id} aria-label="{s.book_id ? 'Stop following' : 'Remove'} {s.title || s.url}"
							onclick={() => { stopping = s; confirmStop = true; }}>{s.book_id ? 'Stop' : 'Remove'}</button>
					</div>
				</li>
			{/each}
		</ul>
	{:else}
		<p class="text-sm text-muted">No stories yet.</p>
	{/if}
</section>

<ConfirmDialog bind:open={confirmStop} title={stopping?.book_id ? `Stop following ${stopping.title}?` : 'Remove this story?'}
	confirmLabel={stopping?.book_id ? 'Stop following' : 'Remove'} onconfirm={() => { const s = stopping; if (s) return change(s, () => stories.remove(s.id)); }}>
	{stopping?.book_id ? 'The book stays in the library with the chapters it has.' : 'It has not been added to the library.'}
</ConfirmDialog>
