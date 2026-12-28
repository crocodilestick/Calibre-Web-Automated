<script lang="ts">
	// Settings > Import > Move from another book server: its database dump in, then a look at what
	// would happen, the move itself, and a report. The server side is cps/migration.
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { ApiError, moveIn, type MoveAccount, type MoveApp, type MoveCheck, type MoveChoice, type MoveIn, type MovePerson, type MoveProblem, type MoveSignIn } from '$api';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { formatBytes } from '$lib/format';
	import { humanize, Task } from '$lib/task.svelte';

	const POLL_MS = 2000;
	const APPS: Record<MoveApp, { name: string; command: string }> = {
		grimmory: {
			name: 'Grimmory',
			command: `docker exec mariadb sh -c 'mariadb-dump -u"\${MYSQL_USER:-$MARIADB_USER}" -p"\${MYSQL_PASSWORD:-$MARIADB_PASSWORD}" "\${MYSQL_DATABASE:-$MARIADB_DATABASE}"' > grimmory.sql`
		},
		bookorbit: {
			name: 'BookOrbit',
			command: `docker exec bookorbit-db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > bookorbit.sql`
		}
	};
	const PROBLEMS: Record<MoveProblem, string> = {
		no_file: 'File not found',
		spare_files: 'Extra files left behind',
		failed: 'Couldn’t be added',
		library: 'Library not made',
		account: 'Account not made',
		ereader_mail: 'eReader address not taken over',
		koreader: 'KOReader password not taken over',
		reading: 'Reading place not taken over',
		highlight: 'Highlight not taken over',
		bookmark: 'Bookmark not taken over'
	};
	const SIGN_IN: Record<MoveSignIn, string> = {
		password: 'Signs in with the old password',
		sso: 'Signs in through your sign-in provider',
		reset: 'Needs a new password from you, on the Users page',
		own: 'Keeps the account and password it had here'
	};
	// [what, why it stays]
	const LEFT_OUT: Record<string, [string, string]> = {
		place_notes: ['Notes on a place without marked text', 'in CWA a note belongs to a highlight.'],
		journal_entries: ['Journal entries', 'CWA has no reading journal.'],
		bookmarks: ['Bookmarks in PDFs, comics and audiobooks', 'CWA keeps bookmarks in EPUBs only.'],
		pdf_highlights: ['PDF highlights', 'CWA can’t read where the old app put them. You can make new ones in CWA’s reader.'],
		unplaced_highlights: ['Highlights without a place in the book', 'the old app didn’t save where they belong.'],
		highlight_styles: ['Underlines and strike-throughs', 'they come over as plain highlights.'],
		opds_passwords: ['OPDS passwords', 'not needed. OPDS apps sign in with the CWA name and password.'],
		narrators: ['Narrators', 'CWA has no field for them.'],
		subtitles: ['Subtitles', 'CWA has no field for them.'],
		custom_fields: ['Custom fields', 'CWA’s own custom columns belong to the library, so you make them yourself.'],
		content_limits: ['Limits on what someone may see', 'someone may see only books that are on several lists at once, and CWA keeps one list per person. Only the first comes over, so they can see more books than before. Check their allowed tags under Users.'],
		books_without_file: ['Books without a file', 'every book in CWA has a file.']
	};
	// Why a magic shelf stays: the field of the rule, as the old apps name it.
	const RULES: Record<string, string> = {
		narrator: 'the narrator', subtitle: 'the subtitle', isbn: 'the ISBN', isbn13: 'the ISBN', isbn10: 'the ISBN',
		library: 'the library', shelf: 'a shelf that didn’t come over', collection: 'a collection that didn’t come over',
		seriesTotal: 'the length of the series', seriesStatus: 'the state of the series', seriesGaps: 'gaps in the series', seriesPosition: 'the place in the series',
		metadataScore: 'the metadata score', metadataPresence: 'whether a detail is filled in', isPhysical: 'whether it is a physical book',
		abridged: 'whether it is abridged', audiobookDuration: 'the length of the audiobook', audiobookCodec: 'the audio format',
		audiobookChapterCount: 'the number of chapters', audiobookBitrate: 'the audio bitrate', audioCover: 'the audiobook’s cover',
		communityRating: 'ratings from other sites', communityRatingCount: 'ratings from other sites', storyArc: 'the story arc', authorGender: 'the author’s gender',
		originalPublishedYear: 'the year it first came out', startedAt: 'the day someone started it', fileAvailability: 'whether the file is there',
		lockStatus: 'locked details', storyGuide: 'the story guide'
	};
	const ruleName = (rule: string) =>
		RULES[rule] ??
		(/^cawpile/.test(rule) ? 'CAWPILE scores'
			: rule.startsWith('custom:') ? 'a custom field'
			: /(Rating|ReviewCount)$/.test(rule) && !/^(personal|age|content)/.test(rule) ? 'ratings from other sites'
			: null);
	/** CWA has no such field, or it has the field but not this kind of rule on it. */
	const whyShelf = (rule: string | null) => {
		if (!rule) return 'CWA can’t read its rules.';
		const name = ruleName(rule);
		return name ? `CWA has no rule for ${name}.` : `CWA has no matching rule for “${humanize(rule.replace(/([A-Z])/g, '_$1'))}”.`;
	};
	const ERRORS: Record<string, string> = {
		not_a_dump: 'This isn’t a database copy CWA can read. Make one with the command above.',
		powershell: 'PowerShell changed the letters in this file while saving it. Run the command in another shell, such as Command Prompt or WSL.',
		encoding: 'The text in this file isn’t UTF-8, so names would come out wrong. Make the copy again with the command above.',
		custom_format: 'This copy is in PostgreSQL’s own format. Make it again with the command above.',
		inserts: 'This copy was made with --inserts. Make it again without that option.',
		incomplete: 'This file ends too early. Make the copy again, and wait until the command finishes.',
		damaged: 'This file is damaged. Make the copy again.',
		version: 'This database is from a version CWA doesn’t know. Update the old server, start it once, then make the copy again.',
		no_data: 'This copy holds the tables but no data. Make it again with the command above.',
		interrupted: 'CWA restarted during the move. Start it again and it carries on where it was.',
		stopped: 'You stopped the move. What is in stays. Start it again to carry on.'
	};

	let info = $state<MoveIn | null>(null);
	let loaded = $state(false);
	let app = $state<MoveApp>('grimmory');
	let folder = $state('');
	let choices = $state<Record<string, MoveChoice>>({});
	let checked = $state<MoveCheck | null>(null);
	let input: HTMLInputElement | undefined = $state();
	let uploadError = $state('');
	let starting = $state(false);
	let forgetting = $state(false);
	const load = new Task();
	const act = new Task();

	const count = (n: number, one: string, many: string) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
	const books = (n: number) => count(n, 'book', 'books');
	const busy = $derived(info?.phase === 'queued' || info?.phase === 'running');
	const share = $derived(Math.round((info?.progress ?? 0) * 100));
	const from = $derived(info ? APPS[info.app]?.name ?? info.app : '');
	const problem = $derived(info?.error ? (ERRORS[info.error.code] ?? info.error.message) : '');
	const holds = $derived(
		info
			? [
					books(info.holds.books),
					count(info.holds.people, 'person', 'people'),
					count(info.holds.shelves, 'shelf', 'shelves'),
					count(info.holds.places, 'reading place', 'reading places'),
					count(info.holds.highlights, 'highlight', 'highlights'),
					count(info.holds.reviews, 'rating or review', 'ratings and reviews'),
					count(info.holds.bookmarks ?? 0, 'bookmark', 'bookmarks'),
					count(Math.round(info.holds.hours ?? 0), 'hour of reading time', 'hours of reading time')
				]
			: []
	);
	const leftOut = $derived(Object.entries(info?.report?.left_out ?? info?.holds.left_out ?? {}));
	const leftShelves = $derived(info?.report?.left_shelves ?? info?.holds.left_shelves ?? []);
	/** Two people can't become one account. */
	const clash = $derived.by(() => {
		const taken = new Set<number>();
		for (const p of info?.people ?? []) {
			const account = choices[p.id]?.account;
			if (typeof account !== 'number') continue;
			if (taken.has(account)) return info?.accounts.find((a) => a.id === account)?.name ?? '';
			taken.add(account);
		}
		return '';
	});
	const tooBig = $derived(!!checked && checked.bytes > checked.free);
	const result = $derived.by(() => {
		const r = info?.report;
		if (!r) return [];
		const rows: [string, number | undefined][] = [
			['Books added', r.books_added],
			['Books you had already', r.books_known],
			['More formats of a book', r.formats_added],
			['Accounts made', r.accounts_added],
			['Shared libraries made', r.libraries],
			['Shelves', r.shelves],
			['Magic shelves', r.magic_shelves],
			['Books marked read', r.read],
			['Books being read', r.reading],
			['Reading places', r.places],
			['Highlights', r.highlights],
			['Ratings', r.ratings],
			['Reviews', r.reviews],
			['Bookmarks', r.bookmarks],
			['Reading sessions', r.sessions],
			['Yearly goals', r.goals],
			['Books whose file wasn’t found', r.books_missing],
			['Books that couldn’t be added', r.books_failed]
		];
		return rows.filter((row): row is [string, number] => !!row[1]);
	});

	function show(next: MoveIn | { phase: 'empty' }) {
		const before = info;
		info = next.phase === 'empty' ? null : (next as MoveIn);
		loaded = true;
		if (!info) return;
		if (before?.uploaded_at === info.uploaded_at && before.phase === info.phase) return;
		folder ||= info.folder;
		checked = null;
		choices = Object.fromEntries(info.people.map((p) => [p.id, choiceFor(p, info!.chosen[p.id])]));
	}
	/** The choice of the last start, unless its new account has been made since. */
	function choiceFor(p: MovePerson, chosen?: MoveChoice): MoveChoice {
		if (chosen && !(chosen.account === 'new' && p.name_taken)) return chosen;
		return { account: p.account, child: chosen?.child ?? !!p.libraries };
	}
	async function refresh() {
		const r = await load.run(() => moveIn.get());
		if (r) show(r);
	}
	onMount(() => {
		refresh();
		const timer = setInterval(() => {
			if (!document.hidden && busy) refresh();
		}, POLL_MS);
		return () => clearInterval(timer);
	});

	async function pick(files: FileList | null) {
		const file = files?.[0];
		if (!file) return;
		uploadError = '';
		act.busy = true;
		act.error = '';
		try {
			show(await moveIn.upload(file));
		} catch (e) {
			const known = e instanceof ApiError ? ERRORS[e.code] : undefined;
			uploadError = known ?? (e instanceof Error ? e.message : String(e));
		} finally {
			act.busy = false;
			if (input) input.value = '';
		}
	}
	async function check() {
		checked = null;
		checked = (await act.run(() => moveIn.check(folder.trim()))) ?? null;
	}
	async function start() {
		const r = await act.run(() => moveIn.start(folder.trim(), choices));
		if (r) show(r);
	}
	async function stop() {
		const r = await act.run(() => moveIn.stop(), 'Stopping after the books it is adding now.');
		if (r) show(r);
	}
	async function forget() {
		await act.run(() => moveIn.forget());
		if (!act.error) {
			info = null;
			checked = null;
			folder = '';
		}
	}
	function setAccount(person: MovePerson, value: string) {
		const account: MoveAccount = value === 'new' || value === 'skip' ? value : Number(value);
		choices[person.id] = { ...choices[person.id], account };
	}
	const brings = (p: MovePerson) =>
		[
			p.shelves && count(p.shelves, 'shelf', 'shelves'),
			p.read && `${p.read.toLocaleString()} read`,
			p.places && count(p.places, 'reading place', 'reading places'),
			p.highlights && count(p.highlights, 'highlight', 'highlights'),
			p.reviews && count(p.reviews, 'rating or review', 'ratings and reviews'),
			p.bookmarks && count(p.bookmarks, 'bookmark', 'bookmarks'),
			p.hours >= 1 && count(Math.round(p.hours), 'hour of reading time', 'hours of reading time')
		].filter(Boolean).join(' · ');
</script>

<Section id="move-in" title="Move from another book server" description="Bring books, people, shelves and reading progress over from Grimmory or BookOrbit">
	{#snippet actions()}
		{#if busy}
			<button type="button" class="btn-ghost" disabled={act.busy} onclick={stop}>Stop</button>
		{:else if info?.phase === 'done'}
			<button type="button" class="btn-ghost" disabled={act.busy} onclick={() => (forgetting = true)}>Clear</button>
		{:else if info}
			<button type="button" class="btn-ghost" disabled={act.busy} onclick={() => (forgetting = true)}>Start over</button>
		{/if}
	{/snippet}

	{#if act.error}<Notice kind="error">{act.error}</Notice>{/if}
	{#if act.done}<Notice kind="success">{act.done}</Notice>{/if}
	{#if load.error}<Notice kind="error">{load.error}</Notice>{/if}

	{#if !loaded}
		{#if load.busy}<p class="text-sm text-muted">Loading…</p>{/if}
	{:else if !info}
		<div class="space-y-4 text-sm">
			<p class="text-muted">Your old server and its files stay as they are. CWA works from a copy of its database and copies the books.</p>
			<label class="block">You are moving from<WikiHelp label="You are moving from" />
				<select class="input mt-1 w-full sm:w-60" bind:value={app}>
					{#each Object.entries(APPS) as [id, { name }] (id)}<option value={id} translate="no">{name}</option>{/each}
				</select>
			</label>
			<ol class="list-decimal space-y-3 pl-5">
				<li>
					On the machine that runs {APPS[app].name}, save a copy of its database:
					<pre class="mt-2 rounded-md border border-line bg-surface-2 p-3 text-xs break-words whitespace-pre-wrap" translate="no"><code>{APPS[app].command}</code></pre>
					<p class="mt-1 text-xs text-subtle">The first name after <code>exec</code> is the database’s container. Yours may be called something else; <code>docker ps</code> lists the names.</p>
				</li>
				<li>Give CWA’s container read-only access to the old server’s folders, below <code>/cwa-move</code>. <a class="text-accent underline" href="{base}/wiki/start/moving">Which folders, step by step</a>.</li>
				<li>Add the database copy here. Nothing is moved until you say so.</li>
			</ol>
			{#if uploadError}<Notice kind="error">{uploadError}</Notice>{/if}
			<input bind:this={input} type="file" accept=".sql,.gz" class="sr-only" tabindex="-1" aria-hidden="true" data-testid="move-file" onchange={(e) => pick(e.currentTarget.files)} />
			<button type="button" class="btn-primary" disabled={act.busy} onclick={() => input?.click()}>{act.busy ? 'Reading…' : 'Add database copy'}</button>
		</div>
	{:else if busy}
		<p class="text-sm" role="status">{info.phase === 'queued' && !share ? 'Waiting for its turn.' : `Moving in from ${from}: ${share}%`}</p>
		<div class="mt-3 h-1.5 overflow-hidden rounded bg-line" role="progressbar" aria-label="Move" aria-valuemin="0" aria-valuemax="100" aria-valuenow={share}>
			<div class="h-full bg-accent transition-[width]" style="width:{Math.max(2, share)}%"></div>
		</div>
		<p class="mt-2 text-xs text-subtle">You can leave this page. If CWA restarts, start the move again and it carries on where it was.</p>
	{:else if info.phase === 'done' && info.report}
		{@const report = info.report}
		<p class="text-sm text-fg">The move from {from} is finished.</p>
		<dl class="mt-3 grid gap-x-8 text-sm sm:grid-cols-2">
			{#each result as [label, n] (label)}
				<div class="flex justify-between gap-4 border-b border-line py-1.5"><dt class="text-muted">{label}</dt><dd class="tabular-nums">{n.toLocaleString()}</dd></div>
			{/each}
		</dl>
		{#if report.accounts.length}
			<h3 class="mt-5 text-sm font-semibold">People</h3>
			<ul class="mt-1 divide-y divide-line text-sm">
				{#each report.accounts as a (a.account)}
					<li class="py-2">
						<p><span translate="no">{a.account}</span>{#if a.child}{' '}<span class="text-subtle">(child account)</span>{' '}<a class="text-accent underline" href="{base}/admin/libraries">Change</a>{/if}</p>
						<p class="text-xs text-subtle">{SIGN_IN[a.sign_in]}{#if a.koreader}{'. '}<span>KOReader keeps its password too</span>{/if}</p>
					</li>
				{/each}
			</ul>
		{/if}
		{#if report.listed.length}
			<details class="mt-4 text-sm">
				<summary class="cursor-pointer text-accent">What to look at ({(report.problems ?? report.listed.length).toLocaleString()})</summary>
				<ul class="mt-2 max-h-80 divide-y divide-line overflow-y-auto">
					{#each report.listed as p, i (i)}
						<li class="py-2"><p class="break-words">{PROBLEMS[p.what] ?? p.what}: <span translate="no">{p.about}</span></p>
							{#if p.detail}<p class="text-xs break-all text-subtle" translate="no">{p.detail}</p>{/if}</li>
					{/each}
				</ul>
			</details>
		{/if}
		{#if report.ratings || report.reviews}<p class="mt-3 text-sm text-muted">Ratings and reviews are still private. Each person can share theirs on the book’s page.</p>{/if}
		{@render left()}
		<p class="mt-4 text-sm text-muted">Next, connect each Kobo and KOReader to CWA: they still use the old server. Each person does that from their own <a class="text-accent underline" href="{base}/profile">profile</a>. For KOReader, first turn on its sync under Settings › KOReader. If someone added books to the old server since, make a new database copy and move again. Only the new books are added.</p>
	{:else}
		{#if problem}<Notice kind="error">{problem}</Notice>{/if}
		<p class="text-sm"><span translate="no">{from}</span>: {holds.join(', ')}.</p>
		{@render left()}

		<form class="mt-5" onsubmit={(e) => { e.preventDefault(); check(); }}>
			<label class="block text-sm">Folder with the old server’s files<WikiHelp label="Folder with the old server’s files" />
				<div class="mt-1 flex flex-wrap gap-2">
					<input class="input min-w-0 flex-1 basis-60" required bind:value={folder} oninput={() => (checked = null)} spellcheck="false" autocomplete="off" />
					<button class={checked ? 'btn-outline' : 'btn-primary'} disabled={act.busy || !folder.trim()}>{act.busy && !checked ? 'Looking…' : 'Check the files'}</button>
				</div>
			</label>
			<p class="mt-1 text-xs text-subtle">As CWA’s container sees it. A large library can take a few minutes to check.</p>
		</form>

		{#if checked}
			<div class="mt-4 rounded-md border border-line bg-surface-2 p-4 text-sm" data-testid="move-check">
				<p>{books(checked.new)} will be added ({formatBytes(checked.bytes) || '0 B'}, {formatBytes(checked.free) || '0 B'} free).{#if checked.known}{' '}<span>{books(checked.known)} are here already.</span>{/if}</p>
				{#if checked.libraries.length}<p class="mt-1">Shared libraries: <span translate="no">{checked.libraries.join(', ')}</span></p>{/if}
				{#if checked.covers > checked.covers_found}
					<p class="mt-1 text-muted">{checked.covers_found.toLocaleString()} of {checked.covers.toLocaleString()} covers found. The rest are taken from the book files. For all of them, mount the old server’s data folder too.</p>
				{/if}
				{#if checked.spare_files}<p class="mt-1 text-muted">Left behind: {count(checked.spare_files, 'extra file', 'extra files')}. CWA keeps one file per format, so only the first track of a multi-file audiobook comes over.</p>{/if}
				{#if checked.missing}
					<details class="mt-1">
						<summary class="cursor-pointer text-danger">{books(checked.missing)} not found in this folder</summary>
						<ul class="mt-1 text-xs break-all text-subtle" translate="no">{#each checked.missing_files as path (path)}<li>{path}</li>{/each}</ul>
					</details>
				{/if}
				{#if tooBig}<p class="mt-1 text-danger">There isn’t enough free space for these books.</p>{/if}
			</div>
		{/if}

		<h3 class="mt-6 text-sm font-semibold">People</h3>
		<ul class="mt-1 divide-y divide-line">
			{#each info.people as p (p.id)}
				{@const choice = choices[p.id]}
				{#if choice}
					<li class="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3">
						<div class="min-w-0 flex-1 basis-56 text-sm">
							<p class="break-words"><span translate="no">{p.name}</span>{#if p.admin}{' '}<span class="text-subtle">(admin)</span>{/if}{#if !p.active}{' '}<span class="text-subtle">(switched off)</span>{/if}</p>
							{#if brings(p)}<p class="text-xs text-subtle">{brings(p)}</p>{/if}
							{#if choice.account === 'new'}
								<p class="text-xs text-subtle">{SIGN_IN[p.sign_in]}</p>
								{#if p.libraries}<p class="mt-1 text-xs text-muted">Could open only <span translate="no">{p.libraries.join(', ')}</span> there. In CWA, only a child’s account can be limited like that.</p>{/if}
								{#if choice.child}<p class="mt-1 text-xs text-muted">An adult checks what a child uploads.</p>{/if}
							{/if}
						</div>
						<div class="flex w-full flex-col gap-2 sm:w-56">
							<select class="input w-full" aria-label="Account for {p.name}" value={String(choice.account)} onchange={(e) => setAccount(p, e.currentTarget.value)}>
								{#if !p.name_taken}<option value="new">New account</option>{/if}
								{#each info.accounts as a (a.id)}<option value={String(a.id)}>Add to {a.name}</option>{/each}
								<option value="skip">Leave out</option>
							</select>
							{#if choice.account === 'new' && !p.admin}
								<select class="input w-full" aria-label="Adult or child: {p.name}" value={choice.child ? 'child' : 'adult'} onchange={(e) => (choice.child = e.currentTarget.value === 'child')}>
									<option value="adult">Adult: opens every book</option>
									<option value="child">{p.libraries ? 'Child: sees only those' : 'Child: sees only what you allow'}</option>
								</select>
							{/if}
						</div>
					</li>
				{/if}
			{/each}
		</ul>
		{#if clash}<p class="mt-2 text-sm text-danger">Two people are set to become {clash}. Pick a different account for one of them.</p>{/if}

		<div class="mt-5 flex flex-wrap items-center gap-3">
			<button type="button" class="btn-primary" disabled={act.busy || !checked || !!clash || tooBig} onclick={() => (starting = true)}>{info.phase === 'failed' ? 'Carry on' : 'Start the move'}</button>
			{#if !checked}<p class="text-xs text-subtle">Check the files first.</p>{/if}
		</div>
	{/if}
</Section>

{#snippet left()}
	{#if leftOut.length}
		<details class="mt-3 text-sm">
			<summary class="cursor-pointer text-accent">What stays behind, and why</summary>
			<ul class="mt-2 list-disc space-y-1 pl-5 text-muted">
				{#each leftOut as [what, n] (what)}
					{#if what === 'magic_shelves' || what === 'smart_scopes'}
						<li>
							<span class="text-fg">{what === 'smart_scopes' ? 'Smart scopes' : 'Magic shelves'} ({n.toLocaleString()})</span>: each uses a rule CWA doesn’t have, so it would show the wrong books.
							<ul class="mt-1 space-y-0.5">
								{#each leftShelves as s, i (i)}<li><span translate="no">{s.name}{s.person ? ` (${s.person})` : ''}</span>: {whyShelf(s.rule)}</li>{/each}
							</ul>
						</li>
					{:else}
						<li><span class="text-fg">{LEFT_OUT[what]?.[0] ?? humanize(what)} ({n.toLocaleString()})</span>{#if LEFT_OUT[what]}: {LEFT_OUT[what][1]}{/if}</li>
					{/if}
				{/each}
			</ul>
			<p class="mt-2 text-muted">Nothing is deleted. It all stays on your old server.</p>
		</details>
	{/if}
{/snippet}

<ConfirmDialog bind:open={starting} title="Start the move?" confirmLabel="Start" onconfirm={start}>
	{books(checked?.new ?? 0)} will be copied into your library. There is no undo button, so back up CWA’s config folder and library first if you use them already.
</ConfirmDialog>
<ConfirmDialog bind:open={forgetting} title={info?.phase === 'done' ? 'Clear this report?' : 'Start over?'} confirmLabel={info?.phase === 'done' ? 'Clear' : 'Start over'} onconfirm={forget}>
	{info?.phase === 'done' ? 'Books and accounts stay. Only the report goes.' : 'CWA forgets the database copy. Anything moved already stays.'}
</ConfirmDialog>
