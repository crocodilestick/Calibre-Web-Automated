<script lang="ts">
	import '$lib/night-shelf/night-shelf.css';
	import { base, assets } from '$app/paths';
	import { goto, beforeNavigate } from '$app/navigation';
	import { ApiError, actions, auth, readHref, type BookDetail, type EditableColumn, type LibraryChoice, type ReadStatus } from '$api';
	import { edit, type BookEdit } from '$lib/api/edit';
	import { session } from '$lib/state/session.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import ValueSearch from '$lib/components/shelves/ValueSearch.svelte';
	import { SPINE_COLOR_NAMES, SPINE_PALETTE, colorIndexFor } from '$lib/spines';
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';
	import { spineColor } from '$lib/night-shelf/spine';
	import MetadataFetch, { type MetadataPatch } from '$lib/components/book/MetadataFetch.svelte';
	import EditQueueBar from '$lib/components/queue/EditQueueBar.svelte';
	import { editQueue } from '$lib/state/edit-queue.svelte';
	import { leaveRemovedBook, placeOrList } from '$lib/last-place';
	import { saveStaged } from '$lib/book/staged-save';
	import '$lib/book/cover-fx.css';
	import { COVER_FX, coverFx, fxLayers, landingFrom, type CoverFx } from '$lib/book/cover-fx';
	import { FIELD_ORDER, landDelays, wasText, type FieldKey } from '$lib/book/pending-field';
	import { fromInput, inputs, wasColumn, type ColumnInput } from '$lib/book/custom-columns';
	import { keepTyping } from '$lib/book/keep-typing';
	import { removals } from '$lib/book/removal';
	import RemoveDialog, { type RemovalKind } from '$lib/components/book/RemoveDialog.svelte';
	import ColumnField from '$lib/components/book/ColumnField.svelte';
	import PendingField from '$lib/components/book/PendingField.svelte';

	let { data } = $props();

	interface Form {
		title: string;
		title_sort: string;
		author_sort: string;
		authors: string[];
		series: string;
		series_index: string;
		tags: string[];
		publisher: string;
		languages: string[];
		rating: number;
		pubdate: string;
		description: string;
		identifiers: { type: string; val: string }[];
		/** Custom columns by id. */
		columns: Record<string, ColumnInput>;
	}

	function toForm(b: BookDetail): Form {
		return {
			title: b.title,
			title_sort: b.title_sort ?? '',
			author_sort: b.author_sort ?? '',
			authors: b.authors.map((a) => a.name),
			series: b.series?.name ?? '',
			series_index: b.series_index != null ? String(b.series_index) : '',
			tags: b.tags.map((t) => t.name),
			publisher: b.publishers[0]?.name ?? '',
			languages: b.languages.map((l) => String(l.id)),
			rating: b.rating ?? 0,
			pubdate: b.pubdate ? b.pubdate.slice(0, 10) : '',
			description: b.description_html ?? '',
			identifiers: b.identifiers.map((i) => ({ type: i.type, val: i.val })),
			columns: inputs(b.editable_columns)
		};
	}

	// svelte-ignore state_referenced_locally
	let book = $state<BookDetail>(data.book);
	// svelte-ignore state_referenced_locally
	let original = $state<Form>(toForm(data.book));
	// svelte-ignore state_referenced_locally
	let form = $state<Form>(toForm(data.book));

	const canEdit = $derived(session.can('edit') || session.can('admin'));
	const languageNames = $derived(Object.fromEntries(book.languages.map((l) => [String(l.id), l.name])));
	const canDelete = $derived(session.can('delete_books'));
	/** Whoever else has the book: they see every edit. */
	const alsoIn = $derived(book.in_libraries.filter((l) => l.kind !== 'own').map((l) => l.name));
	const libraries = $derived(!!session.user?.library_targets?.length);

	const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

	/** Only the fields that differ from what the server last returned. */
	const changes = $derived.by(() => {
		const c: BookEdit = {};
		const f = form;
		const o = original;
		if (f.title.trim() !== o.title) c.title = f.title.trim();
		if (!same(f.authors, o.authors)) c.authors = f.authors;
		if (f.title_sort.trim() && f.title_sort.trim() !== o.title_sort) c.title_sort = f.title_sort.trim();
		if (f.author_sort.trim() && f.author_sort.trim() !== o.author_sort) c.author_sort = f.author_sort.trim();
		if (f.series.trim() !== o.series) c.series = f.series.trim() || null;
		if (f.series_index.trim() !== o.series_index)
			c.series_index = f.series_index.trim() ? Number(f.series_index) : null;
		if (!same(f.tags, o.tags)) c.tags = f.tags;
		if (f.publisher.trim() !== o.publisher) c.publisher = f.publisher.trim() || null;
		if (!same(f.languages, o.languages)) c.languages = f.languages;
		if (f.rating !== o.rating) c.rating = f.rating || null;
		if (f.pubdate !== o.pubdate) c.pubdate = f.pubdate || null;
		if (f.description !== o.description) c.description = f.description || null;
		const ids = f.identifiers.filter((i) => i.type.trim() && i.val.trim());
		if (!same(ids, o.identifiers))
			c.identifiers = Object.fromEntries(ids.map((i) => [i.type.trim(), i.val.trim()]));
		const columns = (book.editable_columns ?? []).filter((x) => !same(f.columns[x.id], o.columns[x.id]));
		if (columns.length)
			c.custom_columns = Object.fromEntries(columns.map((x) => [x.id, fromInput(x, f.columns[x.id])]));
		return c;
	});
	/** Fields with a change; a custom column is `custom_columns.<id>`, as in the server's errors. */
	const dirtyKeys = $derived(
		new Set(
			Object.keys(changes).flatMap((key) =>
				key === 'custom_columns' ? Object.keys(changes.custom_columns ?? {}).map((id) => `${key}.${id}`) : [key]
			)
		)
	);

	/** Put one field back to what the server last returned. */
	function undoField(key: FieldKey) {
		(form as Record<FieldKey, unknown>)[key] = structuredClone($state.snapshot(original)[key]);
	}
	/** Fields settling after a save: key -> delay in seconds. */
	let landed = $state<Map<string, number>>(new Map());
	let landedTimer: ReturnType<typeof setTimeout> | undefined;
	function landFields(keys: string[], coverToo: boolean) {
		if (fx === 'off' || !keys.length) return;
		clearTimeout(landedTimer);
		landed = landDelays(keys, coverToo);
		landedTimer = setTimeout(() => (landed = new Map()), 2000);
	}
	/** Props every PendingField shares. */
	const pf = (key: FieldKey) => ({
		pending: dirtyKeys.has(key),
		was: wasText(key, original),
		onundo: () => undoField(key),
		effects: fx !== 'off',
		landDelay: landed.get(key) ?? null,
		phase: FIELD_ORDER.indexOf(key) * 0.9
	});
	const pfColumn = (c: EditableColumn, i: number) => ({
		pending: dirtyKeys.has(`custom_columns.${c.id}`),
		was: wasColumn(c),
		onundo: () => (form.columns[c.id] = structuredClone($state.snapshot(original.columns[c.id]))),
		effects: fx !== 'off',
		landDelay: landed.get(`custom_columns.${c.id}`) ?? null,
		phase: (FIELD_ORDER.length + i) * 0.9
	});
	/** Cover URL from "Apply selected", held as a preview until Save. */
	let stagedCover = $state<string | null>(null);
	const dirty = $derived(dirtyKeys.size > 0 || !!stagedCover);

	let saving = $state(false);
	let notice = $state<{ kind: 'ok' | 'error'; text: string; field?: string } | null>(null);

	function errorText(e: unknown) {
		return e instanceof Error ? e.message : String(e);
	}

	/** `sent`: the form when the save began. What was typed since stays, as an unsaved change. */
	function accept(b: BookDetail, sent: Form) {
		const now = $state.snapshot(form) as Form;
		const saved = toForm(b);
		form = { ...keepTyping(sent, now, saved), columns: keepTyping(sent.columns, now.columns, saved.columns) };
		original = toForm(b);
		book = b;
	}

	/** Saved at least once on this visit (for the edit queue's tally). */
	let savedHere = $state(false);

	/** Saves the changes; true when there was nothing to save or the save worked. */
	async function save(): Promise<boolean> {
		if (saving) return false;
		if (!dirty) return true;
		if (!form.title.trim()) return fail({ kind: 'error', text: 'A book needs a title.', field: 'title' });
		if (!form.authors.length)
			return fail({ kind: 'error', text: 'A book needs at least one author.', field: 'authors' });
		if (form.series_index.trim() && !Number.isFinite(Number(form.series_index)))
			return fail({ kind: 'error', text: 'Series number must be a number.', field: 'series_index' });
		saving = true;
		notice = null;
		const id = book.id;
		const cover = stagedCover;
		const savedKeys = [...dirtyKeys];
		const sent = $state.snapshot(form) as Form;
		try {
			const r = await saveStaged(
				{ fields: changes, cover },
				{ update: (c) => edit.update(id, c), setCover: (url) => edit.coverUrl(id, url) }
			);
			if (!r.ok && r.stage === 'fields') {
				const field = r.error instanceof ApiError ? r.error.message.split(':')[0] : undefined;
				const column = book.editable_columns?.find((c) => field === `custom_columns.${c.id}`);
				const text = errorText(r.error);
				notice = { kind: 'error', text: column && field ? text.replace(field, column.label) : text, field };
				return false;
			}
			if (r.book) accept(r.book, sent);
			if (cover && r.ok) land();
			if (r.book) landFields(savedKeys, !!cover && r.ok);
			if (cover) {
				coverBust = Date.now();
				savedFailed = false;
			}
			if (stagedCover === cover) stagedCover = null; // not one picked meanwhile
			if (!r.ok) {
				// The fields are saved; hand the URL back so Fetch can retry it.
				coverUrl = cover ?? '';
				if (r.book) savedHere = true;
				notice = {
					kind: 'error',
					text: r.book
						? `Details saved, but the cover failed: ${errorText(r.error)} The old cover is unchanged. Its URL is back in the box under the cover.`
						: `The cover failed: ${errorText(r.error)} The old cover is unchanged. Its URL is back in the box under the cover.`
				};
				return false;
			}
			notice = { kind: 'ok', text: 'Saved.' };
			savedHere = true;
			return true;
		} finally {
			saving = false;
		}
	}

	function fail(n: NonNullable<typeof notice>) {
		notice = n;
		return false;
	}

	// Edit queue -------------------------------------------------------------
	const queued = $derived(editQueue.active && editQueue.has(book.id));
	$effect(() => {
		if (queued) editQueue.focus(book.id);
	});

	async function go(next: number | null) {
		await goto(next === null ? await placeOrList(editQueue.returnTo) : `${base}/book/${next}/edit`);
	}

	async function queueNext() {
		if (!(await save())) return;
		go(editQueue.advance(savedHere ? 'saved' : 'skipped'));
	}

	function discardOk() {
		if (dirty && !window.confirm('Discard unsaved changes to this book?')) return false;
		form = toForm(book); // nothing left for beforeNavigate to warn about
		stagedCover = null;
		return true;
	}

	function queueSkip() {
		if (!discardOk()) return;
		go(editQueue.advance(savedHere ? 'saved' : 'skipped'));
	}

	function queueBack() {
		if (!discardOk()) return;
		const prev = editQueue.back();
		if (prev !== null) go(prev);
	}

	function queueEnd() {
		if (!discardOk()) return;
		if (savedHere) editQueue.outcomes = { ...editQueue.outcomes, [book.id]: 'saved' };
		editQueue.finish(true);
		go(null);
	}

	function revert() {
		form = toForm(book);
		stagedCover = null;
		notice = null;
	}

	function onkeydown(e: KeyboardEvent) {
		if ((e.metaKey || e.ctrlKey) && e.key === 's') {
			e.preventDefault();
			save();
		} else if (queued && (e.metaKey || e.ctrlKey) && e.key === 'Enter') {
			e.preventDefault();
			queueNext();
		}
	}

	beforeNavigate((nav) => {
		if (dirty && !saving && nav.type !== 'leave' && !window.confirm('Discard unsaved changes?')) nav.cancel();
	});

	// Cover ------------------------------------------------------------------
	let coverPreview = $state<string | null>(null);
	let coverFile = $state<File | null>(null);
	let coverUrl = $state('');
	let coverBusy = $state(false);
	let coverError = $state('');
	let dragging = $state(false);
	let coverBust = $state(0);

	// Floating preview (lib/book/cover-fx) ------------------------------------
	let fx = $state<CoverFx>(coverFx(session.user?.cover_preview_fx));
	const layers = $derived(fxLayers(fx));
	const floating = $derived(fx !== 'off' && !!(coverPreview || stagedCover));
	let coverEl = $state<HTMLElement | null>(null);
	let landing = $state<{ t0: string; r0: string } | null>(null);
	let landTimer: ReturnType<typeof setTimeout> | undefined;

	/** Drop the floating cover into place with a flash: the cover is now saved. */
	function land() {
		if (fx === 'off') return;
		clearTimeout(landTimer);
		landing = landingFrom(coverEl);
		landTimer = setTimeout(() => (landing = null), 1300);
	}

	async function chooseFx(next: CoverFx) {
		const before = fx;
		fx = next;
		try {
			await auth.updateProfile({ cover_preview_fx: next });
			if (session.user) session.user.cover_preview_fx = next;
		} catch (e) {
			fx = before;
			coverError = errorText(e);
		}
	}

	/** Generated cover: its colour's place in the palette, or null when the preview is another image. */
	let drawnColor = $state<number | null>(null);
	let coverDrawing = $state(false);
	let drawing = 0;

	function pickCover(file: File | undefined | null) {
		coverError = '';
		if (!file) return;
		if (!file.type.startsWith('image/')) return (coverError = 'That is not an image.');
		stopDrawing();
		stagedCover = null;
		if (coverPreview) URL.revokeObjectURL(coverPreview);
		coverFile = file;
		coverPreview = URL.createObjectURL(file);
	}

	/** The cloth cover with the title and author in the form, as a preview like a chosen image. */
	async function generateCover(color = colorIndexFor(book.id, form.title.trim())) {
		const mine = ++drawing;
		const before = drawnColor;
		drawnColor = color;
		coverDrawing = true;
		coverError = '';
		try {
			const file = await edit.drawnCover(book.id, form.title.trim(), form.authors[0] ?? '', color);
			// another colour, another image or Cancel came first
			if (mine !== drawing) return;
			pickCover(file);
			drawnColor = color;
		} catch (e) {
			if (mine !== drawing) return;
			drawnColor = before;
			coverDrawing = false;
			coverError = errorText(e);
		}
	}

	/** Forget a cover being drawn: its answer is no longer wanted. */
	function stopDrawing() {
		drawing++;
		drawnColor = null;
		coverDrawing = false;
	}

	function clearCoverPick() {
		stopDrawing();
		if (coverPreview) URL.revokeObjectURL(coverPreview);
		coverPreview = null;
		coverFile = null;
	}

	async function uploadCover() {
		coverBusy = true;
		coverError = '';
		try {
			const b = coverFile ? await edit.coverFile(book.id, coverFile) : await edit.coverUrl(book.id, coverUrl.trim());
			book = { ...book, cover_url: b.cover_url, cover_srcset: b.cover_srcset };
			coverBust = Date.now();
			savedFailed = drawnFailed = false;
			land();
			clearCoverPick();
			coverUrl = '';
		} catch (e) {
			coverError = errorText(e);
		} finally {
			coverBusy = false;
		}
	}

	// Without a cover of its own, or with its file gone, a book shows the cloth cover it has
	// everywhere else.
	let savedFailed = $state(false);
	let drawnFailed = $state(false);
	const drawnSrc = $derived(edit.drawnCoverUrl(book.id, book.title, book.authors[0]?.name ?? ''));
	const coverSrc = $derived(
		coverPreview ??
			stagedCover ??
			(book.cover_url && !savedFailed
				? book.cover_url + (coverBust ? (book.cover_url.includes('?') ? '&' : '?') + 'v=' + coverBust : '')
				: drawnFailed
					? `${assets}/generic_cover.svg`
					: drawnSrc)
	);

	// Original cover dimensions, or null while loading or showing a fallback.
	let coverResolution = $state<string | null>(null);

	$effect(() => {
		coverResolution = null;

		if (!coverPreview && !stagedCover && (!book.cover_url || savedFailed)) return;

		const src = coverPreview ?? stagedCover ??
			coverSrc.replace(/\/(sm|md|lg)(?=\?|$)/, '/og');

		const img = new Image();

		img.onload = () => {
			coverResolution = `${img.naturalWidth} × ${img.naturalHeight} px`;
		};

		img.src = src;

		// An earlier cover may finish loading after another has been picked.
		return () => {
			img.onload = null;
		};
	});

	// Status -----------------------------------------------------------------
	let statusBusy = $state(false);
	let statusError = $state('');
	const statuses: { value: ReadStatus; label: string }[] = [
		{ value: 'unread', label: 'Unread' },
		{ value: 'in_progress', label: 'Reading' },
		{ value: 'finished', label: 'Finished' }
	];

	async function setStatus(status: ReadStatus) {
		if (status === book.read_status) return;
		statusBusy = true;
		statusError = '';
		try {
			const r = await edit.setRead(book.id, status);
			book = { ...book, read_status: r.read_status, read: r.read };
		} catch (e) {
			statusError = errorText(e);
		} finally {
			statusBusy = false;
		}
	}

	async function toggleArchive(box: HTMLInputElement) {
		statusBusy = true;
		statusError = '';
		try {
			const r = await edit.setArchived(book.id, !book.archived);
			book = { ...book, archived: r.archived };
		} catch (e) {
			box.checked = book.archived;
			statusError = errorText(e);
		} finally {
			statusBusy = false;
		}
	}

	// Formats & delete -------------------------------------------------------
	let confirmFormat = $state<string | null>(null);
	let formatError = $state('');
	let removing = $state(false);
	const canRemove = $derived(removals(book.in_libraries, session.removalAccount).length > 0);

	function size(bytes: number | null) {
		if (!bytes) return '';
		const mb = bytes / 1_048_576;
		return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
	}

	async function removeFormat(fmt: string) {
		formatError = '';
		try {
			await edit.removeFormat(book.id, fmt);
			book = { ...book, formats: book.formats.filter((f) => f.format !== fmt) };
		} catch (e) {
			formatError = errorText(e);
		} finally {
			confirmFormat = null;
		}
	}

	async function removed(kind: RemovalKind, message: string, library?: LibraryChoice) {
		if (kind !== 'delete') {
			// Still here, with any unsaved edits.
			if (library) book = { ...book, in_libraries: book.in_libraries.filter((l) => l.id !== library.id) };
			notice = { kind: 'ok', text: message };
			return;
		}
		form = toForm(book); // nothing left to warn about
		stagedCover = null;
		if (queued) {
			// Deleted books drop out of the queue tally; carry on with the next one.
			const next = editQueue.advance('skipped');
			await (next === null ? leaveRemovedBook(editQueue.returnTo) : goto(`${base}/book/${next}/edit`, { replaceState: true }));
			return;
		}
		await leaveRemovedBook();
	}

	// Online metadata -------------------------------------------------------
	let metaOpen = $state(false);
	const metaQuery = $derived([form.title.trim() || book.title, form.authors[0] ?? book.authors[0]?.name ?? ''].filter(Boolean).join(' '));

	function applyMeta(p: MetadataPatch, label: string) {
		const { identifiers, cover_url, ...fields } = p;
		Object.assign(form, fields);
		if (identifiers) {
			const merged = form.identifiers.filter((i) => i.type.trim() && !(i.type.trim().toLowerCase() in identifiers));
			for (const [type, val] of Object.entries(identifiers)) merged.push({ type, val });
			form.identifiers = merged;
		}
		if (cover_url) {
			clearCoverPick();
			coverError = '';
			coverUrl = '';
			stagedCover = cover_url;
		}
		notice = {
			kind: 'ok',
			text: `${label} applied to the form${cover_url ? ', cover included' : ''}. Review, then save.`
		};
	}

	const fieldErr = (name: string) => notice?.kind === 'error' && notice.field === name;
</script>

<svelte:window {onkeydown} />
<svelte:head><title>Edit {book.title} · Calibre-Web Automated</title></svelte:head>

<div class="ns -mx-4 -mb-6 px-4 pt-2 pb-8 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8">
	{#if queued && canEdit}
		<EditQueueBar {dirty} {saving} onnext={queueNext} onskip={queueSkip} onback={queueBack} onend={queueEnd} />
	{/if}
	<header class="mb-8 flex flex-wrap items-end justify-between gap-4">
		<div class="min-w-0">
			<a href="{base}/book/{book.id}" class="ns-eyebrow hover:underline">← Back to the book</a>
			<h1 class="ns-title mt-2 truncate text-4xl sm:text-5xl">{book.title}</h1>
			<p class="ns-muted mt-1 text-sm [overflow-wrap:anywhere]">{book.authors.map((a) => a.name).join(' & ')}</p>
		</div>
		{#if canEdit}
			<div class="flex flex-wrap items-center gap-2">
				<button class="ns-btn" type="button" onclick={() => (metaOpen = true)}>Fetch metadata</button>
				{#if dirty}
					<span class="ns-faint text-xs">{dirtyKeys.size} unsaved {dirtyKeys.size === 1 ? 'change' : 'changes'}</span>
					<button class="ns-btn" type="button" onclick={revert} disabled={saving}>Revert</button>
				{/if}
				<button class="ns-btn ns-btn-brass" type="button" onclick={save} disabled={!dirty || saving}>
					{saving ? 'Saving…' : 'Save changes'}
				</button>
			</div>
		{/if}
	</header>

	{#if notice}
		<p class="ns-note mb-6" class:is-error={notice.kind === 'error'} class:is-ok={notice.kind === 'ok'} role="status">
			{notice.text}
		</p>
	{/if}
	{#if canEdit && libraries}
		<p class="ns-faint -mt-4 mb-6 text-xs">There is one copy of every book in CWA, so what you change here changes for everyone who has it.</p>
	{/if}
	{#if !canEdit}
		<p class="ns-note mb-6">You can change your reading status here. Editing metadata needs the edit permission.</p>
	{/if}

	<div class="grid grid-cols-1 gap-10 lg:grid-cols-[17rem_minmax(0,1fr)]">
		<!-- Left: cover and status -->
		<aside class="space-y-8">
			<section class="ns-card">
				<h2 class="ns-label">Cover</h2>
				<div
					class="cfx fx-{fx}"
					class:is-floating={floating}
					class:is-landing={!!landing}
					style:--cfx-t0={landing?.t0}
					style:--cfx-r0={landing?.r0}
					role="group"
					aria-label="Cover; drop an image to replace it"
					ondragover={(e) => {
						if (!canEdit) return;
						e.preventDefault();
						dragging = true;
					}}
					ondragleave={() => (dragging = false)}
					ondrop={(e) => {
						if (!canEdit) return;
						e.preventDefault();
						dragging = false;
						pickCover(e.dataTransfer?.files[0]);
					}}
				>
					<div class="cfx-shadow"></div>
					<div class="cfx-dust" aria-hidden="true">
						{#each [-4, -3, -2, -1, 0, 1, 2, 3, 4, 5] as d (d)}
							<i style:left="{(d - 0.5) * 25}px" style:--x="{(d - 0.5) * 17}px"></i>
						{/each}
					</div>
					<div class="cfx-cover" bind:this={coverEl}>
						<div
							class="cfx-face shadow-[0_10px_24px_rgb(0_0_0/0.5)] ring-1 ring-[var(--ns-line)] transition"
							class:is-dragging={dragging}
						>
							<img
								src={coverSrc}
								alt="Cover of {book.title}"
								class="cfx-img h-full w-full object-cover"
								onerror={() => {
									if (stagedCover && coverSrc === stagedCover)
										coverError = "This preview didn't load here. Save will still try to fetch it.";
									else if (coverSrc === drawnSrc) drawnFailed = true;
									else if (!coverPreview) savedFailed = true;
								}}
							/>
							{#if floating}
								{#if layers.scry}
									<div class="cfx-layer cfx-scry-shade"><i></i></div>
									<div class="cfx-layer cfx-scry-glow"><i></i></div>
									<div class="cfx-layer cfx-scry"><i></i><i></i></div>
								{/if}
								{#if layers.mist}
									<div class="cfx-layer cfx-mist-shade"><i></i></div>
									<div class="cfx-layer cfx-mist"><i></i><i></i></div>
								{/if}
								{#if layers.wane}<div class="cfx-layer cfx-wane"></div>{/if}
							{/if}
						</div>
						{#if floating && layers.echo}
							<div class="cfx-layer cfx-echo" aria-hidden="true"><img src={coverSrc} alt="" /><img src={coverSrc} alt="" /></div>
						{/if}
						{#if coverPreview || stagedCover}
							<!-- half off a generated cover: its title is in this corner -->
							<span class="absolute z-10 {drawnColor === null ? 'top-2 left-2' : '-top-2.5 right-2'} rounded-sm bg-[var(--ns-brass)] px-1.5 py-0.5 text-[0.65rem] font-semibold tracking-wider text-[var(--ns-brass-ink)] uppercase">Preview</span>
						{/if}
					</div>
					<div class="cfx-ring"></div>
					<div class="cfx-flash"></div>
				</div>
				{#if coverResolution}
					<p class="ns-note mt-2 text-center text-xs tabular-nums">
						{coverResolution}
					</p>
				{/if}
				{#if canEdit}
					<div class="mt-5 space-y-2">
						{#if coverPreview}
							{#if drawnColor !== null}
								<fieldset class="mx-auto grid w-fit grid-cols-5 gap-x-3 gap-y-2.5 pb-1.5" disabled={coverBusy}>
									<legend class="sr-only">Cover colour</legend>
									{#each SPINE_PALETTE as [cloth], i (cloth)}
										<label class="cursor-pointer" title={SPINE_COLOR_NAMES[i].label}>
											<input
												type="radio"
												name="cover-colour"
												class="peer sr-only"
												checked={drawnColor === i}
												onchange={() => generateCover(i)}
												aria-label={SPINE_COLOR_NAMES[i].label}
											/>
											<span
												class="block size-7 rounded-full ring-1 ring-[var(--ns-line)] outline-offset-2 outline-[var(--ns-brass)] peer-checked:outline-2 peer-focus-visible:outline-3"
												style="background:{cloth}"
											></span>
										</label>
									{/each}
								</fieldset>
							{/if}
							<div class="flex gap-2">
								<button class="ns-btn ns-btn-brass flex-1" type="button" onclick={uploadCover} disabled={coverBusy || coverDrawing}>
									{coverBusy ? 'Uploading…' : 'Use this cover'}
								</button>
								<button class="ns-btn" type="button" onclick={clearCoverPick} disabled={coverBusy}>Cancel</button>
							</div>
						{:else if stagedCover}
							<p class="ns-faint text-center text-xs">New cover from the metadata search. It replaces the current one when you save.</p>
							<button class="ns-btn w-full" type="button" onclick={() => ((stagedCover = null), (coverError = ''))} disabled={saving}>Keep current cover</button>
						{:else}
							<label class="ns-btn w-full cursor-pointer">
								<Icon name="upload" size={16} />Choose image…
								<input type="file" accept="image/*" class="sr-only" onchange={(e) => pickCover(e.currentTarget.files?.[0])} />
							</label>
							<button class="ns-btn w-full" type="button" onclick={() => generateCover()} disabled={coverBusy || coverDrawing || !form.title.trim()}>
								<Icon name="wand_sparkles" size={16} />Generate cover
							</button>
							<form
								class="flex gap-2"
								onsubmit={(e) => {
									e.preventDefault();
									if (coverUrl.trim()) uploadCover();
								}}
							>
								<input class="ns-input !py-1.5 text-xs" type="url" placeholder="…or paste an image URL" bind:value={coverUrl} aria-label="Cover image URL" />
								<button class="ns-btn !px-3" type="submit" disabled={!coverUrl.trim() || coverBusy}>Fetch</button>
							</form>
							<p class="ns-faint text-center text-xs">You can also drop an image on the cover.</p>
						{/if}
						{#if coverError}<p class="text-xs text-[var(--ns-danger)]">{coverError}</p>{/if}
						<label class="ns-faint flex items-center flex-wrap justify-center gap-2 pt-1 text-xs">
							Preview effect
							<select
								class="ns-input !w-auto max-w-full !py-1 text-xs"
								value={fx}
								onchange={(e) => chooseFx(e.currentTarget.value as CoverFx)}
							>
								{#each COVER_FX as f (f.id)}<option value={f.id}>{f.label}</option>{/each}
							</select>
						</label>
					</div>
				{/if}
			</section>

			<section class="ns-card">
				<h2 class="ns-label">Your copy</h2>
				<div class="flex flex-wrap overflow-hidden rounded-[0.3rem] border border-[var(--ns-line)]" role="radiogroup" aria-label="Reading status">
					{#each statuses as s (s.value)}
						<button
							type="button"
							role="radio"
							aria-checked={book.read_status === s.value}
							disabled={statusBusy}
							class="flex-auto px-1.5 py-2 text-xs transition {book.read_status === s.value
								? 'bg-[var(--ns-brass)] font-semibold text-[var(--ns-brass-ink)]'
								: 'ns-muted hover:bg-[var(--ns-ground-3)]'}"
							onclick={() => setStatus(s.value)}>{s.label}</button
						>
					{/each}
				</div>
				<label class="mt-4 flex cursor-pointer items-center justify-between gap-3 text-sm">
					<span>
						Hide for me
						<span class="ns-faint block text-xs">Leaves your lists and your Kobo; nobody else notices</span>
					</span>
					<input type="checkbox" class="size-4 accent-[var(--ns-brass)]" checked={book.archived} disabled={statusBusy} onchange={(e) => toggleArchive(e.currentTarget)} />
				</label>
				{#if statusError}<p class="mt-2 text-xs text-[var(--ns-danger)]">{statusError}</p>{/if}
			</section>
		</aside>

		<!-- Right: metadata, formats, delete -->
		<div class="min-w-0 space-y-10">
			<form
				class="ns-card grid grid-cols-1 gap-5 sm:grid-cols-6"
				onsubmit={(e) => {
					e.preventDefault();
					save();
				}}
			>
				<fieldset class="contents" disabled={!canEdit}>
					<PendingField class="sm:col-span-6" {...pf('title')}>
						{#snippet label()}<label class="ns-label" for="f-title">Title</label>{/snippet}
						<input id="f-title" class="ns-input ns-title !text-2xl" class:is-dirty={dirtyKeys.has('title')} class:is-error={fieldErr('title')} bind:value={form.title} required />
					</PendingField>
					<PendingField class="sm:col-span-6" {...pf('authors')}>
						{#snippet label()}<label class="ns-label" for="f-authors">Authors <span class="ns-faint normal-case tracking-normal">· Enter to add</span></label>{/snippet}
						<ChipsInput id="f-authors" bind:values={form.authors} separator="&" placeholder="Add an author" suggest="author" label="Author" dirty={dirtyKeys.has('authors')} />
					</PendingField>
					<details class="sm:col-span-6" open={dirtyKeys.has('title_sort') || dirtyKeys.has('author_sort')}>
						<summary class="ns-label !list-item cursor-pointer">Sort order</summary>
						<div class="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
							<PendingField class="" {...pf('title_sort')}>
								{#snippet label()}<label class="ns-label" for="f-title-sort">Title sort</label>{/snippet}
								<input id="f-title-sort" class="ns-input" class:is-dirty={dirtyKeys.has('title_sort')} class:is-error={fieldErr('title_sort')} bind:value={form.title_sort} />
							</PendingField>
							<PendingField class="" {...pf('author_sort')}>
								{#snippet label()}<label class="ns-label" for="f-author-sort">Author sort</label>{/snippet}
								<input id="f-author-sort" class="ns-input" class:is-dirty={dirtyKeys.has('author_sort')} class:is-error={fieldErr('author_sort')} bind:value={form.author_sort} />
							</PendingField>
						</div>
						<p class="ns-faint mt-1 text-xs">How the book files under A–Z. Filled in automatically from the title and authors; change it to override, e.g. "Hobbit, The".</p>
					</details>
					<PendingField class="sm:col-span-4" {...pf('series')}>
						{#snippet label()}<label class="ns-label" for="f-series">Series</label>{/snippet}
						<ValueSearch id="f-series" class="ns-input {dirtyKeys.has('series') ? 'is-dirty' : ''}" field="series" label="Series" operator="equal" placeholder="None" value={form.series} onchange={(v) => (form.series = v)} />
					</PendingField>
					<PendingField class="sm:col-span-2" {...pf('series_index')}>
						{#snippet label()}<label class="ns-label" for="f-index">Number</label>{/snippet}
						<input id="f-index" class="ns-input" class:is-dirty={dirtyKeys.has('series_index')} class:is-error={fieldErr('series_index')} inputmode="decimal" bind:value={form.series_index} placeholder="1" />
					</PendingField>
					<PendingField class="sm:col-span-6" {...pf('tags')}>
						{#snippet label()}<label class="ns-label" for="f-tags">Tags</label>{/snippet}
						<ChipsInput id="f-tags" bind:values={form.tags} placeholder="Add a tag" suggest="tag" label="Tag" dirty={dirtyKeys.has('tags')} />
					</PendingField>
					<PendingField class="sm:col-span-3" {...pf('publisher')}>
						{#snippet label()}<label class="ns-label" for="f-publisher">Publisher</label>{/snippet}
						<ValueSearch id="f-publisher" class="ns-input {dirtyKeys.has('publisher') ? 'is-dirty' : ''}" field="publisher" label="Publisher" operator="equal" placeholder="" value={form.publisher} onchange={(v) => (form.publisher = v)} />
					</PendingField>
					<PendingField class="sm:col-span-3" {...pf('pubdate')}>
						{#snippet label()}<label class="ns-label" for="f-pubdate">Published</label>{/snippet}
						<input id="f-pubdate" type="date" class="ns-input [color-scheme:dark]" class:is-dirty={dirtyKeys.has('pubdate')} class:is-error={fieldErr('pubdate')} bind:value={form.pubdate} />
					</PendingField>
					<PendingField class="sm:col-span-3" {...pf('languages')}>
						{#snippet label()}<label class="ns-label" for="f-langs">Languages</label>{/snippet}
						<ChipsInput id="f-langs" bind:values={form.languages} placeholder="Add a language" suggest="language" label="Language" names={languageNames} dirty={dirtyKeys.has('languages')} />
					</PendingField>
					<PendingField class="sm:col-span-3" {...pf('rating')}>
						{#snippet label()}<span class="ns-label">Rating</span>{/snippet}
						<div class="ns-input flex min-h-[var(--pf-row,2.75rem)] items-center gap-1 !py-1" role="radiogroup" aria-label="Rating">
							{#each [1, 2, 3, 4, 5] as star (star)}
								{@const full = form.rating >= star * 2}
								{@const half = !full && form.rating === star * 2 - 1}
								<button
									type="button"
									role="radio"
									aria-checked={form.rating === star * 2}
									aria-label="{star} star{star > 1 ? 's' : ''}"
									title="Click twice for a half star"
									class="relative text-2xl leading-none transition hover:scale-110 {full || half ? 'text-[var(--ns-brass)]' : 'text-[var(--ns-line)]'}"
									onclick={() => (form.rating = form.rating === star * 2 ? star * 2 - 1 : star * 2)}
								>
									{#if half}<span class="absolute inset-0 overflow-hidden text-[var(--ns-brass)]" style="width:50%">★</span><span class="text-[var(--ns-line)]">★</span>{:else}★{/if}
								</button>
							{/each}
							{#if form.rating}
								<button type="button" class="ns-faint ml-2 text-xs hover:text-[var(--ns-ink)]" onclick={() => (form.rating = 0)}>Clear</button>
							{/if}
						</div>
					</PendingField>
					<PendingField class="sm:col-span-6" {...pf('description')}>
						{#snippet label()}<label class="ns-label" for="f-desc">Description <span class="ns-faint normal-case tracking-normal">· HTML allowed</span></label>{/snippet}
						<textarea id="f-desc" rows="8" class="ns-input font-serif leading-relaxed" class:is-dirty={dirtyKeys.has('description')} bind:value={form.description}></textarea>
					</PendingField>
					<PendingField class="sm:col-span-6" block {...pf('identifiers')}>
						{#snippet label()}<span class="ns-label">Identifiers</span>{/snippet}
						<div class="space-y-2">
							{#each form.identifiers as ident, i (i)}
								<div class="flex gap-2">
									<input class="ns-input !w-32 shrink-0 font-mono text-xs" aria-label="Identifier type" placeholder="isbn" bind:value={ident.type} />
									<input class="ns-input font-mono text-xs" aria-label="Identifier value" bind:value={ident.val} />
									<button type="button" class="ns-btn !px-3" aria-label="Remove identifier" onclick={() => form.identifiers.splice(i, 1)}>×</button>
								</div>
							{/each}
							<button type="button" class="ns-btn !py-1 text-xs" onclick={() => form.identifiers.push({ type: '', val: '' })}>+ Add identifier</button>
						</div>
					</PendingField>
					{#each book.editable_columns ?? [] as column, i (column.id)}
						{@const id = `f-column-${column.id}`}
						{@const dirtyColumn = dirtyKeys.has(`custom_columns.${column.id}`)}
						{@const wrong = fieldErr(`custom_columns.${column.id}`)}
						<PendingField class={column.datatype === 'comments' || column.is_multiple ? 'sm:col-span-6' : 'sm:col-span-3'} {...pfColumn(column, i)}>
							{#snippet label()}<label class="ns-label" for={id}>{column.label}</label>{/snippet}
							<ColumnField {column} {id} bind:value={form.columns[column.id]} dirty={dirtyColumn} error={wrong} />
						</PendingField>
					{/each}
				</fieldset>
			</form>

			<section>
				<h2 class="ns-label !mb-3">Formats</h2>
				{#if book.formats.length}
					<ul class="divide-y divide-[var(--ns-line)] rounded-[0.3rem] border border-[var(--ns-line)]">
						{#each book.formats as f (f.format)}
							<li class="flex flex-wrap items-center gap-3 px-4 py-2.5 text-sm">
								<span class="inline-block size-2.5 rounded-full" style="background:{spineColor(f.format)}"></span>
								<span class="font-semibold tracking-wide">{f.format}</span>
								<span class="ns-faint text-xs">{size(f.size_bytes)}</span>
								<span class="ml-auto flex flex-wrap justify-end gap-2">
									<a class="ns-btn !py-1 text-xs" href={readHref(book.id, f, base)} target="_blank" rel="noopener">{'Read##the button that opens the book'}</a>
									<a class="ns-btn !py-1 text-xs" href={f.download_url}>Download</a>
									{#if canDelete}
										{#if confirmFormat === f.format}
											<button class="ns-btn ns-btn-danger !py-1 text-xs" type="button" onclick={() => removeFormat(f.format)}>Delete {f.format}?</button>
											<button class="ns-btn !py-1 text-xs" type="button" onclick={() => (confirmFormat = null)}>Keep</button>
										{:else}
											<button class="ns-btn !py-1 text-xs" type="button" aria-label="Delete {f.format}" onclick={() => (confirmFormat = f.format)}>Remove</button>
										{/if}
									{/if}
								</span>
							</li>
						{/each}
					</ul>
					{#if formatError}<p class="mt-2 text-xs text-[var(--ns-danger)]">{formatError}</p>{/if}
				{:else}
					<p class="ns-note">This book has no files.</p>
				{/if}
			</section>

			{#if canRemove}
				<section class="rounded-[0.4rem] border border-[rgb(224_113_90/0.35)] p-5">
					<h2 class="ns-title text-2xl">Take it off the shelf</h2>
					<p class="ns-muted mt-1 text-sm">{libraries ? 'Out of one library, or out of CWA for everybody. You choose next.' : 'Deletes the book, all its formats and its folder.'}</p>
					<button class="ns-btn ns-btn-danger mt-4" type="button" onclick={() => (removing = true)}>Remove…</button>
				</section>
			{/if}
		</div>
	</div>
</div>

{#if canEdit}
	<MetadataFetch bind:open={metaOpen} initialQuery={metaQuery} currentCover={book.cover_url?.replace(/\/(sm|md|lg)(?=\?|$)/, '/og') ?? null} language={form.languages[0] ?? null} onapply={applyMeta} />
{/if}

<RemoveDialog
	bind:open={removing}
	ids={[book.id]}
	title="“{book.title}”"
	libraries={book.in_libraries}
	account={session.removalAccount}
	hide={() => actions.setArchived(book.id, true)}
	destroy={() => edit.remove(book.id)}
	ondone={removed}
/>
