<script lang="ts">
	import '$lib/night-shelf/night-shelf.css';
	import { base } from '$app/paths';
	import { onDestroy, onMount } from 'svelte';
	import { api, libraries as librariesApi } from '$api';
	import { edit, uploadFiles, type RecentUpload } from '$lib/api/edit';
	import LibraryPicker from '$lib/components/LibraryPicker.svelte';
	import { session } from '$lib/state/session.svelte';
	import { spineColor, spineHeight } from '$lib/night-shelf/spine';
	import { isUprightSpine } from '$lib/spines';

	// The formats the ingest service can import; the server has the final say.
	const ACCEPT = [
		'epub', 'kepub', 'mobi', 'azw', 'azw3', 'azw4', 'pdf', 'cbz', 'cbr', 'cb7', 'djvu', 'djv', 'fb2', 'fbz',
		'lit', 'lrf', 'odt', 'docx', 'docm', 'rtf', 'txt', 'text', 'md', 'markdown', 'textile', 'html', 'htm', 'xhtml', 'xhtm',
		'shtml', 'shtm', 'htmlz', 'chm', 'cbc', 'prc', 'pdb', 'pml', 'pmlz', 'rb', 'snb', 'tcr', 'txtz', 'acsm', 'kfx', 'kfx-zip',
		'm4b', 'm4a', 'mp4'
	];

	interface Item {
		key: string;
		name: string;
		size?: number;
		state: 'waiting' | 'sending' | RecentUpload['state'];
		error?: string;
		/** Until the server has it. */
		file?: File;
		/** Once the server has it. */
		id?: string;
		book?: RecentUpload['book'];
	}

	const canUpload = $derived(session.can('upload'));

	let into = $state<number[]>();
	const intoNames = $derived((session.user?.library_targets ?? []).filter((t) => into?.includes(t.id)));

	/** A child whose uploads a grown-up looks at first: what still waits, and what was turned down. */
	const checked = $derived(!!session.user?.uploads_checked);
	let mine = $state<{ title: string; waiting: boolean; denied_by: string | null }[]>([]);
	const loadMine = () => librariesApi.myUploads().then((r) => (mine = r.items)).catch(() => {});
	$effect(() => {
		if (session.user?.is_child) loadMine();
	});
	// A sent file becomes a book a little later.
	const again = setInterval(() => {
		if (checked && items.some((i) => i.id) && !document.hidden) loadMine();
	}, 10_000);

	const REASONS = {
		ignored: 'This server is set to ignore this format.',
		timeout: 'The import took too long and was stopped.',
		missing: 'The file was gone from the ingest folder before the import started.',
		cancelled: 'The import was cancelled.',
		error: 'CWA couldn’t import this file.'
	};
	const running = (i: Item) => i.state === 'queued' || i.state === 'importing';

	/** Rows somebody cleared stay away after a refresh; the server forgets uploads after a day. */
	const CLEARED = 'cwa-uploads-cleared';
	const cleared = (): string[] => {
		try {
			return JSON.parse(localStorage.getItem(CLEARED) ?? '[]');
		} catch {
			return [];
		}
	};

	let asking = false;
	async function follow() {
		if (asking || busy || !canUpload) return;
		asking = true;
		const known = items.filter((i) => i.id);
		try {
			const { items: rows } = await edit.uploads();
			if (busy) return; // a file on its way has no id here yet
			const gone = new Set(cleared());
			const seen = new Set(rows.map((r) => r.id));
			// The grown-up's part is in the list below.
			const elsewhere = new Set(rows.filter((r) => r.state === 'asked' || r.state === 'denied').map((r) => r.id));
			if (known.some((i) => elsewhere.has(i.id!))) loadMine();
			const next = items.filter((i) => !i.id || !elsewhere.has(i.id));
			for (const row of rows) {
				if (gone.has(row.id) || elsewhere.has(row.id)) continue;
				const news = { state: row.state, book: row.book, error: row.reason ? REASONS[row.reason] : undefined };
				const item = next.find((i) => i.id === row.id);
				if (item) Object.assign(item, news);
				else next.push({ key: row.id, id: row.id, name: row.name, ...news });
			}
			for (const item of known) if (running(item) && !seen.has(item.id!)) (item.state = 'failed'), (item.error = REASONS.error);
			items = next;
			if (!checked && banner?.kind === 'ok' && !items.some(running)) banner = null;
		} catch {
			// The next round asks again.
		} finally {
			asking = false;
		}
	}
	onMount(follow);
	const following = setInterval(() => {
		if (!document.hidden && items.some(running)) follow();
	}, 2_000);
	onDestroy(() => {
		clearInterval(again);
		clearInterval(following);
	});

	let items = $state<Item[]>([]);
	let dragging = $state(0);
	let progress = $state(0);
	let busy = $state(false);
	let banner = $state<{ kind: 'ok' | 'error'; text: string } | null>(null);

	const ext = (name: string) => name.split('.').pop()?.toLowerCase() ?? '';
	const stem = (name: string) => name.replace(/\.[^.]+$/, '').replace(/[_]+/g, ' ');

	function add(list: FileList | File[] | null | undefined) {
		if (!list) return;
		banner = null;
		const next = [...items];
		const skipped: string[] = [];
		for (const file of Array.from(list)) {
			if (!ACCEPT.includes(ext(file.name))) {
				skipped.push(file.name);
				continue;
			}
			const key = `${file.name}:${file.size}:${file.lastModified}`;
			if (!next.some((i) => i.key === key)) next.push({ key, file, name: file.name, size: file.size, state: 'waiting' });
		}
		items = next;
		if (skipped.length)
			banner = { kind: 'error', text: `Skipped ${skipped.length} file${skipped.length > 1 ? 's' : ''} that aren't books: ${skipped.join(', ')}` };
	}

	function remove(key: string) {
		items = items.filter((i) => i.key !== key);
	}

	const waiting = $derived(items.filter((i) => i.file && (i.state === 'waiting' || i.state === 'failed')));
	const totalBytes = $derived(waiting.reduce((n, i) => n + (i.size ?? 0), 0));

	function size(bytes: number) {
		const mb = bytes / 1_048_576;
		return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
	}

	function sent(item: Item, id: string) {
		item.state = 'queued';
		item.id = item.key = id;
		item.file = undefined;
	}

	async function send() {
		const batch = waiting;
		const libraries = into;
		const names = intoNames.filter((t) => !t.asks).map((t) => (t.kind === 'own' ? 'your library' : t.name));
		if (!batch.length || busy) return;
		busy = true;
		banner = null;
		progress = 0;
		for (const i of batch) (i.state = 'sending'), (i.error = undefined);
		try {
			const { csrf_token } = await api.get<{ csrf_token: string }>('/auth/csrf');
			const result = await uploadFiles(
				batch.map((i) => i.file!),
				csrf_token,
				(p) => (progress = p),
				libraries
			);
			batch.forEach((i, n) => sent(i, result.ids[n]));
			banner = {
				kind: 'ok',
				text: checked
					? `Sent! A grown-up will have a look first. ${result.queued.length === 1 ? 'Your book shows' : 'Your books show'} up in your library when they say yes.`
					: `${result.queued.length} book${result.queued.length === 1 ? '' : 's'} handed to the ingest service. They’ll appear in ${names.length ? names.join(' and ') : 'the library'} once ${result.held_for_review ? 'an admin approves them' : 'processed'}.`
			};
		} catch (e) {
			const err = e as Error & { filename?: string; ids?: string[]; code?: string };
			batch.forEach((i, n) => {
				if (err.ids?.[n]) return sent(i, err.ids[n]);
				i.state = 'failed';
				if (!err.filename || err.filename === i.name) i.error = err.message;
			});
			banner = {
				kind: 'error',
				text:
					err.code === 'uploads_disabled'
						? 'Uploading is turned off on this server. An admin can enable it in the basic configuration.'
						: err.filename
							? `${err.filename}: ${err.message}`
							: err.message
			};
		} finally {
			busy = false;
		}
	}

	const finished = (i: Item) => !!i.id && !running(i);

	function clearDone() {
		const ids = items.filter(finished).map((i) => i.id!);
		// The newest are enough: older ones are past the server's day.
		localStorage.setItem(CLEARED, JSON.stringify([...cleared(), ...ids].slice(-1000)));
		items = items.filter((i) => !finished(i));
	}
</script>

<svelte:head><title>Upload · Calibre-Web Automated</title></svelte:head>

<svelte:window
	ondragenter={(e) => {
		if (e.dataTransfer?.types.includes('Files')) dragging++;
	}}
	ondragleave={() => (dragging = Math.max(0, dragging - 1))}
	ondragover={(e) => e.preventDefault()}
	ondrop={(e) => {
		e.preventDefault();
		dragging = 0;
		if (canUpload && !busy) add(e.dataTransfer?.files);
	}}
/>

<div class="ns -mx-4 -mb-6 min-h-[calc(100dvh-3.5rem)] px-4 pt-2 pb-8 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8">
	<header class="mb-8">
		<p class="ns-eyebrow">New arrivals</p>
		<h1 class="ns-title mt-2 text-5xl">Add books to the shelf</h1>
		<p class="ns-muted mt-2 max-w-2xl text-sm">
			{#if checked}
				A grown-up will have a look first. Your books show up in your library when they say yes.
			{:else}
				Files go to the ingest service, which converts them if needed, fetches metadata and files them in the library. That can take a minute per book.
			{/if}
		</p>
	</header>

	{#if session.user?.features?.web_stories}
		<p class="mb-6"><a class="ns-btn" href="{base}/stories">Add from a story link</a></p>
	{/if}

	{#if !canUpload}
		<p class="ns-note is-error">Your account doesn't have the upload permission. Ask an admin to enable it.</p>
	{:else}
		<label
			class="dropzone group relative flex cursor-pointer flex-col items-center justify-center gap-3 rounded-[0.5rem] border-2 border-dashed px-6 py-14 text-center transition"
			class:is-over={dragging > 0}
		>
			<span class="ns-title text-3xl">{dragging ? 'Let go to add them' : 'Drop books anywhere on this page'}</span>
			<span class="ns-muted text-sm">or <span class="text-[var(--ns-brass)] underline underline-offset-4">choose files</span> · EPUB, PDF, MOBI, AZW3, CBZ, FB2, audiobooks and more</span>
			<input
				type="file"
				multiple
				class="sr-only"
				accept={ACCEPT.map((e) => '.' + e).join(',')}
				disabled={busy}
				onchange={(e) => {
					add(e.currentTarget.files);
					e.currentTarget.value = '';
				}}
			/>
		</label>

		<div class="mt-6"><LibraryPicker bind:value={into} disabled={busy} /></div>

		{#if banner}
			<p class="ns-note mt-6" class:is-error={banner.kind === 'error'} class:is-ok={banner.kind === 'ok'} role="status">
				{banner.text}
			</p>
		{/if}

		{#if items.length}
			<section class="mt-10">
				<div class="mb-3 flex flex-wrap items-end justify-between gap-3">
					<h2 class="ns-label !mb-0">On the cart · {items.length} file{items.length === 1 ? '' : 's'}</h2>
					<div class="flex gap-2">
						{#if items.some(finished)}
							<button class="ns-btn" type="button" onclick={clearDone} disabled={busy}>Clear finished</button>
						{/if}
						{#if busy || waiting.length}
							<button class="ns-btn ns-btn-brass" type="button" onclick={send} disabled={busy}>
								{busy ? `Uploading ${Math.round(progress * 100)}%` : `Upload ${waiting.length} · ${size(totalBytes)}`}
							</button>
						{/if}
					</div>
				</div>

				{#if busy}
					<div class="mb-4 h-1 overflow-hidden rounded-full bg-[var(--ns-ground-3)]">
						<div class="h-full bg-[var(--ns-brass)] transition-[width]" style="width:{progress * 100}%"></div>
					</div>
				{/if}

				<div class="ns-shelf flex min-h-[13rem] flex-wrap items-end gap-2 !pb-0">
					{#each items as item (item.key)}
						<div
							class="ns-spine spine-{item.state}"
							style="--spine:{spineColor(item.name)};height:{spineHeight(item.size) + 1.5}rem"
							title={item.size ? `${item.name} · ${size(item.size)}` : item.name}
						>
							<span class="ns-spine-band"></span>
							<span class="ns-spine-text max-h-[8rem] !text-sm" class:is-upright={isUprightSpine(stem(item.name))}>{stem(item.name)}</span>
							<span class="text-[0.6rem] font-semibold tracking-wider uppercase opacity-80">{ext(item.name)}</span>
						</div>
					{/each}
				</div>

				<ul class="mt-6 divide-y divide-[var(--ns-line)] rounded-[0.3rem] border border-[var(--ns-line)]">
					{#each items as item (item.key)}
						<li class="flex flex-wrap items-center gap-3 px-4 py-2.5 text-sm">
							<span class="inline-block size-2.5 shrink-0 rounded-full" style="background:{spineColor(item.name)}"></span>
							<span class="min-w-0 flex-1 truncate" title={item.name}>
								{#if item.book}<a class="underline decoration-[var(--ns-line)] underline-offset-4 hover:decoration-current" href="{base}/book/{item.book.id}">{item.book.title}</a>{:else}{item.name}{/if}
							</span>
							{#if item.size}<span class="ns-faint text-xs">{size(item.size)}</span>{/if}
							<span
								class="min-w-24 text-right text-xs {item.state === 'done' || item.state === 'duplicate'
									? 'text-[var(--ns-ok)]'
									: item.state === 'failed'
										? 'text-[var(--ns-danger)]'
										: item.state === 'sending' || item.state === 'importing' || item.state === 'held'
											? 'text-[var(--ns-brass)]'
											: 'ns-faint'}"
							>
								{{
									waiting: 'Ready',
									sending: 'Sending…',
									queued: 'Queued',
									importing: 'Importing…',
									done: item.book ? 'In your library' : 'Added',
									duplicate: 'Already in your library',
									held: 'Waiting for approval',
									asked: 'Waiting for a grown-up',
									denied: 'Request denied',
									removed: 'Removed from the library',
									failed: 'Failed'
								}[item.state]}
							</span>
							{#if item.file && item.state !== 'sending'}
								<button class="ns-btn !px-2 !py-0.5 text-xs" type="button" aria-label="Remove {item.name}" onclick={() => remove(item.key)} disabled={busy}>×</button>
							{:else if waiting.length}
								<span class="w-[1.9rem]"></span>
							{/if}
							{#if item.error}
								<p class="w-full pl-5 text-xs text-[var(--ns-danger)]">
									{item.error}
									{#if item.id && session.can('admin')}<a class="underline underline-offset-4" href="{base}/admin/logs">Open the logs</a>{/if}
								</p>
							{/if}
						</li>
					{/each}
				</ul>

				{#if items.some(running)}
					<p class="ns-muted mt-6 text-sm">This list updates by itself. You can leave the page; your uploads stay here for a day.</p>
				{/if}
			</section>
		{/if}

		{#if mine.length}
			<section class="mt-10">
				<h2 class="ns-label">Books you uploaded</h2>
				<ul class="divide-y divide-[var(--ns-line)] rounded-[0.3rem] border border-[var(--ns-line)]" aria-label="Books you uploaded">
					{#each mine as book}
						<li class="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-sm">
							<span class="min-w-0 flex-1 break-words">{book.title}</span>
							<span class="text-xs {book.waiting ? 'text-[var(--ns-brass)]' : 'ns-faint'}">{book.waiting ? 'Waiting for a grown-up' : book.denied_by ? `Request denied by ${book.denied_by}` : 'Request denied'}</span>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	{/if}
</div>

<style>
	.dropzone {
		border-color: var(--ns-line);
		background:
			radial-gradient(ellipse at 50% 120%, rgb(224 176 74 / 0.08), transparent 60%),
			var(--ns-ground-2);
	}
	.dropzone:hover,
	.dropzone.is-over {
		border-color: var(--ns-brass);
		background:
			radial-gradient(ellipse at 50% 120%, rgb(224 176 74 / 0.18), transparent 65%),
			var(--ns-ground-2);
	}
	.spine-sending,
	.spine-importing {
		animation: lean 1.1s ease-in-out infinite alternate;
		transform-origin: bottom center;
	}
	.spine-done,
	.spine-duplicate {
		box-shadow: inset 0 -3px 0 var(--ns-ok);
	}
	.spine-failed {
		box-shadow: inset 0 0 0 2px var(--ns-danger);
	}
	@keyframes lean {
		from {
			transform: rotate(-2deg);
		}
		to {
			transform: rotate(2deg);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.spine-sending,
		.spine-importing {
			animation: none;
		}
	}
</style>
