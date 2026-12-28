<script lang="ts">
	// What children uploaded and asked for, with the answers. In the inbox and on Review > Kids.
	import { onDestroy } from 'svelte';
	import { invalidate, invalidateAll } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, libraries, sources, type BookDownload, type ChildUpload } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import LinkBookDialog from '$lib/components/downloads/LinkBookDialog.svelte';
	import { requestName } from '$lib/downloads';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { session } from '$lib/state/session.svelte';

	let {
		linking = $bindable(null),
		onleave
	}: {
		/** The request whose book is being picked. */
		linking?: BookDownload | null;
		/** A link was followed. */
		onleave?: () => void;
	} = $props();

	let uploads = $state<ChildUpload[]>([]);
	let requests = $state<BookDownload[]>([]);
	let loaded = $state(false);
	let busy = $state(false);
	let error = $state('');
	let done = $state('');

	const say = (e: unknown) => (e instanceof ApiError ? e.message : 'Could not reach the server.');
	const children = $derived([...new Map(uploads.map((u) => [u.child.id, u.child])).values()]);
	const of = (child: { id: number }) => uploads.filter((u) => u.child.id === child.id);

	/** `quiet`: nobody asked for it, so a failure isn't worth a message. */
	async function load(quiet = false) {
		try {
			[uploads, requests] = await Promise.all([
				libraries.childUploads().then((r) => r.items),
				sources.downloads({ children: true, waiting: true, limit: 100 }).then((r) => r.items)
			]);
		} catch (e) {
			if (!quiet) error = say(e);
		} finally {
			loaded = true;
		}
	}

	// Also when something was answered elsewhere: in the inbox while this page is open, or by someone else.
	const counts = $derived(`${session.user?.child_uploads} ${session.user?.child_requests}`);
	$effect(() => {
		void counts;
		load();
	});

	// An upload arrives here a little after the child sent it.
	const again = setInterval(async () => {
		if (busy || linking || document.hidden) return;
		await load(true);
		if (uploads.length !== (session.user?.child_uploads ?? 0)) {
			invalidate('app:session');
			if (session.can('admin')) reviewQueue.refresh();
		}
	}, 15_000);
	onDestroy(() => clearInterval(again));

	async function act(call: () => Promise<unknown>, message: string) {
		if (busy) return;
		busy = true;
		error = done = '';
		try {
			await call();
			done = message;
		} catch (e) {
			error = say(e);
		}
		// Also after an error: someone else may have answered first.
		await load();
		await invalidateAll();
		if (session.can('admin')) reviewQueue.refresh();
		busy = false;
	}

	const answer = (list: ChildUpload[], accept: boolean) => {
		const { child, book } = list[0];
		const added = list.length === 1 ? `“${book.title}” is in ${child.name}’s library.` : `${list.length} books are in ${child.name}’s library.`;
		return act(
			() => libraries.answerUploads(child.id, list.map((u) => u.book.id), accept),
			accept ? added : `“${book.title}” stays in CWA, but not for ${child.name}.`
		);
	};
	const give = (d: BookDownload, bookId: number) =>
		act(() => sources.link(d.id, bookId), `“${requestName(d)}” is in ${d.user.name}’s library.`);
	const refuse = (d: BookDownload) => act(() => sources.decline(d.id), '');
</script>

{#if error}<p class="mb-3 text-sm text-danger" role="alert">{error}</p>{/if}
{#if done}<p class="mb-3 text-sm text-success" role="status">{done}</p>{/if}
{#if !uploads.length && !requests.length}
	<p class="text-sm text-muted">{loaded ? 'Nothing from the kids is waiting.' : 'Looking…'}</p>
{/if}

{#if uploads.length}
	<h2 class="eyebrow">Uploaded by the kids</h2>
	<ul class="divide-y divide-line" aria-label="Uploaded by the kids">
		{#each uploads as u (`${u.child.id} ${u.book.id}`)}
			<li class="flex gap-3 py-3">
				<a class="w-11 shrink-0" href="{base}/book/{u.book.id}" onclick={onleave} tabindex="-1" aria-hidden="true">
					<Cover src={u.book.cover_url} srcset={u.book.cover_srcset} alt="" title={u.book.title} author={u.book.authors[0] ?? ''} seed={u.book.id} />
				</a>
				<div class="min-w-0 flex-1">
					<p class="text-sm break-words">
						{u.child.name} uploaded <a class="font-serif text-base hover:text-accent" href="{base}/book/{u.book.id}" onclick={onleave}>{u.book.title}</a>{#if u.book.authors.length}{' '}<span class="text-muted">by {u.book.authors.join(', ')}</span>{/if}
					</p>
					<div class="mt-2 flex flex-wrap gap-2">
						<button type="button" class="btn-brass min-h-8 px-3 text-sm" disabled={busy} aria-label="Add {u.book.title} to {u.child.name}’s library" onclick={() => answer([u], true)}>Add to {u.child.name}’s library</button>
						<button type="button" class="btn-ghost min-h-8 px-3 text-sm" disabled={busy} aria-label="{u.book.title} is not for {u.child.name}" onclick={() => answer([u], false)}>Not for {u.child.name}</button>
					</div>
				</div>
			</li>
		{/each}
	</ul>
	{#each children.filter((c) => of(c).length > 1) as child (child.id)}
		<button type="button" class="mt-1.5 block text-left text-sm text-accent hover:underline" disabled={busy} onclick={() => answer(of(child), true)}>Add all {of(child).length} from {child.name}</button>
	{/each}
{/if}

{#if requests.length}
	<h2 class="eyebrow {uploads.length ? 'mt-6' : ''}">Asked for by the kids</h2>
	<ul class="divide-y divide-line" aria-label="Asked for by the kids">
		{#each requests as d (d.id)}
			<li class="py-3">
				<p class="text-sm break-words">
					{d.user.name} asks for <span class="font-serif text-base">{requestName(d)}</span>{#if d.authors.length}{' '}<span class="text-muted">by {d.authors.join(', ')}</span>{/if}
				</p>
				{#if d.note}<p class="mt-1 text-sm break-words text-muted">“{d.note}”</p>{/if}
				<div class="mt-2 flex flex-wrap items-center gap-2">
					{#if d.in_library}
						<button type="button" class="btn-brass min-h-8 px-3 text-sm" disabled={busy} onclick={() => give(d, d.in_library!)}>Add to {d.user.name}’s library</button>
						<a class="btn-ghost min-h-8 px-3 text-sm" href="{base}/book/{d.in_library}" onclick={onleave}>See the book</a>
					{:else}
						<button type="button" class="btn-outline min-h-8 px-3 text-sm" disabled={busy} onclick={() => (linking = d)}>Pick a book</button>
						{#if session.user?.features?.download_sources}
							<a class="btn-ghost min-h-8 px-3 text-sm" href="{base}/search/sources?q={encodeURIComponent([d.title, ...d.authors].join(' '))}" onclick={onleave}>Look for it</a>
						{/if}
					{/if}
					<button type="button" class="btn-ghost min-h-8 px-3 text-sm" disabled={busy} aria-label="Say no to {requestName(d)}" onclick={() => refuse(d)}>Say no</button>
				</div>
			</li>
		{/each}
	</ul>
{/if}

{#if linking}
	<LinkBookDialog request={linking} onpick={give} onclose={() => (linking = null)} />
{/if}
