<script lang="ts">
	// "Edit selected" for the user table: the classic /admin/usertable column edits, applied to
	// every selected user at once (POST /admin/users/bulk). Fields left on "unchanged" are not sent.
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { roleLabel, sidebarKeys, sidebarLabel } from '$lib/labels';
	import { languageName } from '$lib/i18n';
	import TagPicker from './TagPicker.svelte';
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';
	import Notice from './Notice.svelte';
	import { adminUserTable, type BulkUserChanges, type UserTableOptions, type AdminUser } from '$lib/api/admin';
	import { Task } from '$lib/task.svelte';

	let {
		options,
		selected,
		onapplied,
		onclose
	}: {
		options: UserTableOptions;
		selected: number[];
		onapplied: (users: AdminUser[]) => void;
		onclose: () => void;
	} = $props();

	type Tri = '' | 'on' | 'off';
	type ListMode = '' | 'replace' | 'add' | 'remove';
	const RESTRICTIONS = [
		{ key: 'allowed_tags', label: 'Allowed tags', column: false },
		{ key: 'denied_tags', label: 'Denied tags', column: false },
		{ key: 'allowed_column_values', label: 'Allowed custom column values', column: true },
		{ key: 'denied_column_values', label: 'Denied custom column values', column: true }
	] as const;
	type RestrictionKey = (typeof RESTRICTIONS)[number]['key'];

	let roles = $state<Record<string, Tri>>(Object.fromEntries(options.roles.map((r) => [r, ''])));
	let sidebar = $state<Record<string, Tri>>(Object.fromEntries(options.sidebar.map((s) => [s, ''])));
	let locale = $state('');
	let language = $state('');
	let kobo = $state<Tri>('');
	let child = $state<Tri>('');
	let libraries = $state<number[]>([]);
	let lists = $state<Record<RestrictionKey, { mode: ListMode; values: string[] }>>({
		allowed_tags: { mode: '', values: [] },
		denied_tags: { mode: '', values: [] },
		allowed_column_values: { mode: '', values: [] },
		denied_column_values: { mode: '', values: [] }
	});
	const task = new Task();

	function triMap(map: Record<string, Tri>) {
		const out = Object.fromEntries(Object.entries(map).filter(([, v]) => v).map(([k, v]) => [k, v === 'on']));
		return Object.keys(out).length ? out : undefined;
	}

	const changes = $derived.by(() => {
		const out: BulkUserChanges = {};
		const r = triMap(roles);
		if (r) out.roles = r;
		const s = triMap(sidebar);
		if (s) out.sidebar = s;
		if (locale) out.locale = locale;
		if (language) out.default_language = language;
		if (kobo) out.kobo_only_shelves_sync = kobo === 'on';
		if (child) out.is_child = child === 'on';
		if (child === 'on') out.libraries = [...libraries];
		for (const { key } of RESTRICTIONS) {
			const { mode, values } = lists[key];
			if (mode === 'replace') out[key] = [...values];
			else if (mode && values.length) out[key] = mode === 'add' ? { add: [...values] } : { remove: [...values] };
		}
		return out;
	});
	const count = $derived(Object.keys(changes).filter((k) => k !== 'libraries').length);

	async function apply() {
		const result = await task.run(() => adminUserTable.bulkUpdate(selected, changes),
			`Updated ${selected.length} user${selected.length === 1 ? '' : 's'}.`);
		if (result) onapplied(result.items);
	}
</script>

{#snippet tri(label: string, value: Tri, set: (v: Tri) => void)}
	<label class="flex items-center justify-between gap-3 py-1 text-sm">
		<span class="min-w-0">{label}<WikiHelp {label} /></span>
		<select class="input w-28 shrink-0 py-1 text-xs" value={value} onchange={(e) => set(e.currentTarget.value as Tri)}>
			<option value="">Unchanged</option>
			<option value="on">On</option>
			<option value="off">Off</option>
		</select>
	</label>
{/snippet}

<section class="rounded-card border border-line bg-surface-2 p-4" aria-label="Edit selected users">
	<header class="mb-3 flex flex-wrap items-baseline gap-2">
		<h3 class="font-serif text-xl">Edit {selected.length} selected</h3>
		<span class="text-xs text-subtle">Only fields you set are changed. All selected users change, or none do.</span>
		<button class="btn-ghost ml-auto" onclick={onclose}>Close</button>
	</header>
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}

	<div class="grid grid-cols-[repeat(auto-fit,minmax(min(16rem,100%),1fr))] gap-6">
		<div>
			<p class="eyebrow mb-1">Roles</p>
			{#each options.roles as role (role)}
				{@render tri(roleLabel(role), roles[role], (v) => (roles[role] = v))}
			{/each}
		</div>
		<div>
			<p class="eyebrow mb-1">Sidebar</p>
			{#each sidebarKeys(options.sidebar) as key (key)}
				{@render tri(sidebarLabel(key), sidebar[key], (v) => (sidebar[key] = v))}
			{/each}
		</div>
		<div class="flex flex-col gap-3">
			<p class="eyebrow">Language &amp; sync</p>
			<label class="text-sm">Interface language<WikiHelp label="Interface language" />
				<select class="input mt-1" bind:value={locale}>
					<option value="">Unchanged</option>
					{#each options.locales as code (code)}<option value={code}>{languageName(code)}</option>{/each}
				</select>
			</label>
			<label class="text-sm">Show books in language<WikiHelp label="Show books in language" />
				<select class="input mt-1" bind:value={language}>
					<option value="">Unchanged</option>
					{#each options.languages as lang (lang.code)}<option value={lang.code}>{lang.name}</option>{/each}
				</select>
			</label>
			{@render tri('Child’s account', child, (v) => (child = v))}
			{#if child === 'on' && options.libraries.length}
				<fieldset class="text-sm">
					<legend>Shared libraries they see<WikiHelp label="Shared libraries they see" /></legend>
					{#each options.libraries as l (l.id)}
						<label class="mt-1 flex items-center gap-2"><input type="checkbox" class="size-4 accent-accent" value={l.id} bind:group={libraries} />{l.name}</label>
					{/each}
				</fieldset>
			{/if}
			{#if options.kobo_support}
				{@render tri('Kobo: sync only selected shelves', kobo, (v) => (kobo = v))}
			{/if}
			{#each RESTRICTIONS as r (r.key)}
				{#if !r.column || options.restricted_column}
					<div class="text-sm">
						<div class="flex items-center justify-between gap-2">
							<span>{r.label}<WikiHelp label={r.label} /></span>
							<select class="input w-28 py-1 text-xs" bind:value={lists[r.key].mode} aria-label="{r.label} change">
								<option value="">Unchanged</option>
								<option value="replace">Replace</option>
								<option value="add">Add</option>
								<option value="remove">Remove</option>
							</select>
						</div>
						{#if lists[r.key].mode}
							<div class="mt-1">
								{#if r.column}
									<ChipsInput id="bulk-{r.key}" bind:values={lists[r.key].values} placeholder="Values, comma separated" />
								{:else}
									<TagPicker label={r.label} bind:values={lists[r.key].values} />
								{/if}
							</div>
							{#if lists[r.key].mode === 'replace' && !lists[r.key].values.length}
								<span class="text-xs text-subtle">Empty clears the list.</span>
							{/if}
						{/if}
					</div>
				{/if}
			{/each}
		</div>
	</div>

	<div class="mt-4 flex flex-wrap justify-end gap-2">
		<button class="ns-btn ns-btn-brass" disabled={!count || task.busy || !selected.length} onclick={apply}>
			{task.busy ? 'Applying…' : `Apply ${count || ''} change${count === 1 ? '' : 's'}`}
		</button>
	</div>
</section>
