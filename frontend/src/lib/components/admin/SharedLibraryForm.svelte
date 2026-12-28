<script lang="ts">
	// A shared library: new, or an existing one.
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import { goto, invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { libraries, type LibraryPerson, type MagicShelfRuleGroup, type Originals, type SharedLibrary } from '$api';
	import { admin as adminApi } from '$lib/api/admin';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import MagicShelfPreview from '$lib/components/shelves/MagicShelfPreview.svelte';
	import RuleGroup from '$lib/components/shelves/RuleGroup.svelte';
	import { cleanGroup, newGroup, normalizeGroup, registerCustomFields, validateGroup } from '$lib/components/shelves/rules';
	import IconPicker from '$lib/shelf-icons/IconPicker.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import Notice from './Notice.svelte';
	import Section from './Section.svelte';
	import Toggle from './Toggle.svelte';

	let { library = null, people, originals }: { library?: SharedLibrary | null; people: LibraryPerson[]; originals: Originals } = $props();

	registerCustomFields(session.user?.custom_columns); // before stored rules that use them are read
	// Seeded once; the form owns them from then on.
	const initial = untrack(() => library);
	const kids = untrack(() => people.filter((p) => p.is_child));
	const stored = initial?.rules ? normalizeGroup(initial.rules) : null;

	let name = $state(initial?.name ?? '');
	let icon = $state(initial?.icon || '📚');
	let picking = $state(false);
	let byRules = $state(!!initial?.rules);
	let rules = $state<MagicShelfRuleGroup>(stored ?? newGroup());
	/** Rules this editor can't show stay as they are unless they are replaced. */
	let keepRules = $state(!!initial?.rules && !stored);
	let keepFolder = $state(untrack(() => originals.writable));
	let seenBy = $state<number[]>(initial ? kids.filter((p) => p.libraries.includes(initial.id)).map((p) => p.id) : []);
	/** Set once saved, so that trying a failed step again doesn't create a second library. */
	let saved = $state<SharedLibrary | null>(initial);
	let problem = $state('');
	const task = new Task();
	const named = $derived(name.trim());

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		problem = '';
		if (!named) return void (problem = 'Give the library a name.');
		if (byRules && !keepRules && (problem = validateGroup(rules))) return;
		const body = {
			name: named,
			icon,
			...(keepRules && byRules ? {} : { rules: byRules ? cleanGroup($state.snapshot(rules) as MagicShelfRuleGroup) : null })
		};
		const done = await task.run(async () => {
			const l = saved ? await libraries.admin.update(saved.id, body) : await libraries.admin.create({ ...body, originals_folder: keepFolder });
			saved = l;
			for (const p of kids) {
				const sees = seenBy.includes(p.id);
				if (sees === p.libraries.includes(l.id)) continue;
				p.libraries = sees ? [...p.libraries, l.id] : p.libraries.filter((i) => i !== l.id);
				await adminApi.users.update(p.id, { libraries: p.libraries });
			}
			return l;
		});
		await invalidate('app:session');
		if (done) await goto(`${base}/admin/libraries`);
	}
</script>

<form onsubmit={submit}>
	<Section title={initial ? initial.name : 'New library'} description="A shared library: every adult can open it, and add and remove books.">
		<div class="flex flex-wrap items-end gap-3">
			<label class="block min-w-0 flex-1 basis-56">
				<span class="mb-1.5 block text-sm">Name<WikiHelp label="Name" /></span>
				<input class="input" bind:value={name} maxlength="60" required placeholder="Kids, Comics, Book club…" />
			</label>
			<button type="button" class="btn-outline" aria-expanded={picking} onclick={() => (picking = !picking)}>
				<MagicShelfIcon {icon} size={18} />
				{picking ? 'Close icons' : 'Change icon'}
			</button>
		</div>
		{#if picking}<div class="mt-3"><IconPicker bind:value={icon} onclose={() => (picking = false)} /></div>{/if}
		{#if initial && named && named !== initial.name}
			<p class="mt-2 text-xs text-muted">Its folder is renamed as well. Drop files into <code class="break-all">{named}/</code> from then on.</p>
		{/if}
	</Section>

	<Section title="Which books are in it?" description="The ones people add. On top of that, CWA can add books by itself.">
		<Toggle bind:checked={byRules} label="Also add books that match rules" hint="By tag, author, language, format and more, now and later. A book you take out stays out, even if it matches." />
		{#if byRules}
			{#if keepRules}
				<div class="mt-3 rounded-xl border border-dashed border-line px-4 py-4 text-sm text-muted">
					The current rules use options this editor can’t show. They are kept.
					<button type="button" class="btn-outline mt-3 flex min-h-8 py-1 text-xs" onclick={() => (keepRules = false)}>Replace rules…</button>
				</div>
			{:else}
				<div class="mt-3"><RuleGroup group={rules} /></div>
				<div class="mt-4"><MagicShelfPreview {rules} /></div>
			{/if}
		{/if}
	</Section>

	{#if kids.length}
		<Section title="Which children see it?" description="Every adult can open it anyway.">
			<div class="flex flex-wrap gap-x-5 gap-y-2">
				{#each kids as p (p.id)}
					<label class="flex cursor-pointer items-center gap-2 text-sm">
						<input type="checkbox" class="size-4 accent-accent" value={p.id} bind:group={seenBy} />{p.name}
					</label>
				{/each}
			</div>
		</Section>
	{/if}

	{#if !initial}
		<Section title="Its folders" description="Files you put in these folders go into this library, in subfolders too.">
			<dl class="divide-y divide-line rounded-xl border border-line px-4 text-sm">
				<div class="py-3">
					<dt>Ingest folder: files are removed once they’re imported</dt>
					<dd class="mt-1 text-muted"><code class="break-all">{originals.ingest_folder}/{named || 'Kids'}/</code></dd>
				</div>
				<div class="py-3">
					<dt>Originals folder: files stay, CWA imports a copy</dt>
					<dd class="mt-1 text-muted"><code class="break-all">{originals.folder}/{named || 'Kids'}/</code></dd>
					<dd class="mt-1">
						<Toggle bind:checked={keepFolder} disabled={!originals.writable} label="Create this folder too"
							hint={originals.writable
								? 'Leave it off if you only use the ingest folder.'
								: originals.problem
									? 'The originals folder isn’t working yet. Settings › Libraries › Folders and files says why.'
									: 'CWA can read your originals folder but not write to it. Create this folder yourself and it works the same.'} />
					</dd>
				</div>
			</dl>
		</Section>
	{/if}

	{#if problem}<Notice kind="error">{problem}</Notice>{/if}
	{#if task.error}
		<Notice kind="error">{#if !initial && saved}“{saved.name}” was created, but not every child sees it yet.{/if} {task.error}</Notice>
	{/if}

	<div class="flex flex-wrap gap-2">
		<button class="btn-primary" disabled={task.busy}>{task.busy ? 'Saving…' : initial ? 'Save changes' : saved ? 'Try again' : 'Create library'}</button>
		<a class="btn-ghost" href="{base}/admin/libraries">Cancel</a>
	</div>
</form>
