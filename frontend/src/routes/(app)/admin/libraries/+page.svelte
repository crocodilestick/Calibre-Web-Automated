<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { libraries, type BookListItem, type LibraryAdmin, type LibraryPerson, type SharedLibrary } from '$api';
	import { admin as adminApi, type UserChanges } from '$lib/api/admin';
	import BookGrid from '$lib/components/BookGrid.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import ChildFields from '$lib/components/admin/ChildFields.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import { Task } from '$lib/task.svelte';
	import { bookCount } from '../../shelves/shelf-sorts';

	let { data } = $props();

	let lib = $state<LibraryAdmin>(null!);
	$effect.pre(() => {
		lib = data.state;
	});
	const task = new Task();
	const adults = $derived(lib.people.filter((p) => !p.is_child && !p.is_guest));
	const names = (ids: number[]) => lib.items.filter((l) => ids.includes(l.id)).map((l) => l.name);

	/** The other pages and the top bar show libraries too. */
	const refreshSession = () => invalidate('app:session');

	async function settings(body: { personal?: boolean; loose_to_all?: boolean }) {
		const r = await task.run(() => libraries.admin.settings(body), 'Saved.');
		if (r) lib = r;
		await refreshSession();
	}

	// ---- the question an installation with several accounts gets once ---------------------
	let children = $state<number[]>([]);
	const undecided = $derived(lib.people.filter((p) => !p.is_admin && !p.is_guest));
	async function decide() {
		const r = await task.run(async () => {
			await libraries.admin.setChildren($state.snapshot(children));
			return libraries.admin.settings({ personal: true });
		}, 'Everyone has their own library now.');
		if (r) lib = r;
		await refreshSession();
	}

	// ---- people --------------------------------------------------------------------------
	let openPerson = $state<number | null>(null);
	let switching = $state<LibraryPerson | null>(null);
	let confirmSwitch = $state(false);
	let confirmOff = $state(false);

	async function change(p: LibraryPerson, body: UserChanges) {
		await task.run(async () => {
			await adminApi.users.update(p.id, body);
			lib = await libraries.admin.get();
		}, 'Saved.');
	}

	function says(p: LibraryPerson) {
		const seen = names(p.libraries).join(', ');
		if (p.is_guest) return !p.is_child ? 'Sees every book that isn’t private' : seen ? `Sees ${seen}` : 'Sees nothing yet';
		const books = p.count === null ? '' : bookCount(p.count);
		if (!p.is_child) return books ? `${books} in their library` : 'Sees every book';
		return seen ? `${books} in their library, also sees ${seen}` : `${books} in their library, sees nothing else`;
	}

	// ---- shared libraries ----------------------------------------------------------------
	let deleting = $state<SharedLibrary | null>(null);
	let confirmDelete = $state(false);
	async function remove(l: SharedLibrary) {
		await task.run(async () => {
			await libraries.admin.remove(l.id);
			lib = await libraries.admin.get();
		}, `${l.name} is deleted. Its books are still in CWA.`);
		await refreshSession();
	}

	// ---- in no library -------------------------------------------------------------------
	let unclaimed = $state<BookListItem[] | null>(null);
	async function showUnclaimed() {
		const r = await task.run(() => libraries.admin.unclaimed());
		if (r) {
			unclaimed = r.items;
			lib.in_no_library = r.total;
		}
	}
	// Adding books from the list reloads the page's data: show what is left.
	$effect(() => {
		if (data.state && unclaimed) libraries.admin.unclaimed().then((r) => (unclaimed = r.items)).catch(() => {});
	});
</script>

<svelte:head><title>Libraries · Admin</title></svelte:head>

{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}

{#if lib.needs_decision}
	<Section title="Set up everyone’s libraries" description="Every adult gets their own, which starts with every book. Nothing changes until someone adds or removes one.">
		{#if undecided.length}
			<p class="text-sm">Are any of these accounts for children?<WikiHelp label="Are any of these accounts for children?" /></p>
			<p class="text-xs text-subtle">A child’s library starts empty, and they see only that and the shared libraries you tick for them. You can change this later.</p>
			<div class="mt-3 flex flex-wrap gap-x-5 gap-y-2">
				{#each undecided as p (p.id)}
					<label class="flex cursor-pointer items-center gap-2 text-sm">
						<input type="checkbox" class="size-4 accent-accent" value={p.id} bind:group={children} />{p.name}
					</label>
				{/each}
			</div>
		{/if}
		<div class="mt-5 flex flex-wrap gap-2">
			<button type="button" class="btn-primary" disabled={task.busy} onclick={decide}>{task.busy ? 'Saving…' : 'Set up libraries'}</button>
			<button type="button" class="btn-ghost" disabled={task.busy} onclick={() => settings({ personal: false })}>No, everyone shares all books</button>
		</div>
	</Section>
{:else}
<Section id="people" title="People" description="An adult can look into every library that isn’t private. A child sees only their own and the ones ticked for them.">
	<Toggle
		bind:checked={() => lib.personal !== false, (on) => (on || lib.personal === null ? settings({ personal: on }) : (confirmOff = true))}
		disabled={task.busy}
		label="Everyone has their own library"
		hint={lib.personal === null
			? 'Starts by itself when you add a second adult. Until then you see every book.'
			: 'CWA opens in it, and Kobo, KOReader, OPDS and automatic emails follow it. Children always have one.'}
	/>
	<ul class="mt-2 divide-y divide-line border-t border-line">
		{#each lib.people as p (p.id)}
			<li class="py-3">
				<div class="flex flex-wrap items-center gap-x-4 gap-y-2">
					<div class="min-w-0 flex-1 basis-48">
						<p class="break-words"><a class="hover:text-accent" href="{base}/admin/users/{p.id}">{p.name}</a></p>
						<p class="text-xs text-subtle">{says(p)}</p>
						{#if p.folder_missing}
							<p class="text-xs text-muted">Their folder is missing. To drop files into this library, create <code class="break-all">{p.name}/</code> inside the ingest folder.</p>
						{/if}
					</div>
					{#if p.is_child}
						<button type="button" class="btn-ghost shrink-0" aria-expanded={openPerson === p.id} aria-label="What {p.name} sees" onclick={() => (openPerson = openPerson === p.id ? null : p.id)}>
							{openPerson === p.id ? 'Close' : 'What they see'}
						</button>
					{/if}
					{#if p.is_admin}
						<span class="chip shrink-0">Administrator</span>
					{:else}
						<select
							class="input w-auto shrink-0"
							aria-label="{p.name} is"
							disabled={task.busy}
							value={p.is_child ? 'child' : 'adult'}
							onchange={(e) => {
								e.currentTarget.value = p.is_child ? 'child' : 'adult';
								switching = p;
								confirmSwitch = true;
							}}
						>
							<option value="adult">{p.is_guest ? 'Sees every book' : 'Adult'}</option>
							<option value="child">{p.is_guest ? 'Sees ticked libraries' : 'Child'}</option>
						</select>
					{/if}
				</div>
				{#if p.is_child && openPerson === p.id}
					<div class="mt-3 rounded-xl border border-line px-4 py-3">
						<ChildFields
							bind:access={() => p.libraries, (ids) => change(p, { libraries: ids })}
							bind:approvers={() => p.approvers, (ids) => change(p, { approvers: ids })}
							bind:checkUploads={() => p.check_uploads, (on) => change(p, { check_uploads: on })}
							libraries={lib.items}
							adults={adults.filter((a) => !a.is_admin)}
							guest={p.is_guest}
							disabled={task.busy}
						/>
					</div>
				{/if}
			</li>
		{/each}
	</ul>
</Section>
{/if}

<Section id="shared" title="Shared libraries" description="For books that belong to nobody in particular, such as Kids or Comics. Every adult can add and remove books.">
	{#snippet actions()}
		<a class="btn-primary" href="{base}/admin/libraries/new">New library</a>
	{/snippet}
	<ul class="divide-y divide-line">
		{#each lib.items as l (l.id)}
			<li class="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
				<span class="grid size-6 shrink-0 place-items-center text-accent"><MagicShelfIcon icon={l.icon} size={18} /></span>
				<div class="min-w-0 flex-1 basis-48">
					<p class="break-words">{l.name}</p>
					<p class="text-xs text-subtle">
						{bookCount(l.count)}{l.rules ? ' · adds matching books by itself' : ''}{l.seen_by.length ? ` · ${l.seen_by.join(', ')} can see it` : ''}
					</p>
					{#if l.folder_missing}
						<p class="text-xs text-muted">Its folder is missing. To drop files into this library, create <code class="break-all">{l.folder}/</code> inside the ingest folder.</p>
					{/if}
				</div>
				<a class="btn-ghost shrink-0" href="{base}/admin/libraries/{l.id}" aria-label="Edit {l.name}">Edit</a>
				<button type="button" class="btn-ghost shrink-0 text-danger" disabled={task.busy} aria-label="Delete {l.name}" onclick={() => ((deleting = l), (confirmDelete = true))}>Delete</button>
			</li>
		{:else}
			<li class="py-3 text-sm text-muted">None yet.</li>
		{/each}
	</ul>
</Section>

<Section id="drop-folders" title="Drop folders" description="Every library has a folder of the same name, inside the ingest folder and the originals folder. Files you put there go into that library.">
	<Toggle
		bind:checked={() => lib.loose_to_all, (on) => settings({ loose_to_all: on })}
		disabled={task.busy}
		label="Loose files go into every adult’s library"
		hint="Loose means outside those folders. With this off, such a book is in no library until someone adds it."
	/>
	<p class="mt-2 text-xs text-subtle">Where the folders are: <a class="text-accent underline" href="{base}/admin/libraries/folders">Folders and files</a>.</p>
</Section>

{#if lib.in_no_library && (lib.personal || lib.items.length)}
	<Section id="in-no-library" title="In no library" description="{bookCount(lib.in_no_library)} {lib.in_no_library === 1 ? 'is' : 'are'} in CWA but in nobody’s library. Everyone finds them under All books, except children.">
		{#if unclaimed}
			<BookGrid items={unclaimed} empty="None left." />
			{#if unclaimed.length < lib.in_no_library}<p class="mt-4 text-xs text-subtle">These are the newest {unclaimed.length}.</p>{/if}
		{:else}
			<button type="button" class="btn-outline" disabled={task.busy} onclick={showUnclaimed}>Show them</button>
		{/if}
	</Section>
{/if}

<ConfirmDialog
	bind:open={confirmSwitch}
	title={switching?.is_guest ? 'Change what guests see?' : switching?.is_child ? `Make ${switching.name} an adult?` : `Make ${switching?.name} a child?`}
	confirmLabel="Change"
	onconfirm={() => {
		const p = switching;
		if (!p) return;
		if (!p.is_child) openPerson = p.id;
		change(p, { is_child: !p.is_child });
	}}
>
	{#if switching?.is_guest}
		{switching.is_child ? 'Guests will see every book that isn’t private.' : 'Guests will only see the libraries you tick next.'}
	{:else if switching?.is_child}
		They get an adult’s library, which starts with every book, and can see all the others that aren’t private.
	{:else}
		Their library starts again, empty, and they see nothing else until you tick shared libraries for them. No book is deleted.
	{/if}
</ConfirmDialog>

<ConfirmDialog bind:open={confirmOff} title="Take away everyone’s library?" confirmLabel="Take them away" danger onconfirm={() => settings({ personal: false })}>
	CWA forgets who added and removed what. The books stay, everyone sees all of them, and each Kobo gets every book. Children keep their libraries.
</ConfirmDialog>

<ConfirmDialog bind:open={confirmDelete} title="Delete the library {deleting?.name}?" confirmLabel="Delete library" danger onconfirm={() => deleting && remove(deleting)}>
	Its books stay in CWA and in every other library.
	{#if deleting?.seen_by.length}{deleting.seen_by.join(', ')} won’t see them any more, unless another library of theirs has them.{/if}
</ConfirmDialog>
