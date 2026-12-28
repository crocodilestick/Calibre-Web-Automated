<script lang="ts">
	// What a child's account sees besides its own library, and who answers when it asks for a book.
	import { base } from '$app/paths';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import Toggle from './Toggle.svelte';

	let {
		access = $bindable(),
		approvers = $bindable(),
		checkUploads = $bindable(),
		libraries,
		adults,
		guest = false,
		disabled = false,
		onchange
	}: {
		access: number[];
		approvers: number[];
		checkUploads: boolean;
		libraries: { id: number; name: string }[];
		adults: { id: number; name: string }[];
		/** The Guest account has no library of its own and can't ask for books. */
		guest?: boolean;
		disabled?: boolean;
		onchange?: () => void;
	} = $props();
</script>

{#snippet ticks(list: { id: number; name: string }[], get: () => number[], set: (ids: number[]) => void)}
	<div class="mt-2 flex flex-wrap gap-x-5 gap-y-2">
		{#each list as item (item.id)}
			<label class="flex cursor-pointer items-center gap-2 text-sm">
				<input
					type="checkbox"
					class="size-4 shrink-0 accent-accent"
					{disabled}
					checked={get().includes(item.id)}
					onchange={(e) => {
						set(e.currentTarget.checked ? [...get(), item.id] : get().filter((i) => i !== item.id));
						onchange?.();
					}}
				/>
				<span class="min-w-0 break-words">{item.name}</span>
			</label>
		{/each}
	</div>
{/snippet}

<fieldset class="min-w-0">
	<legend class="text-sm">{guest ? 'Shared libraries it sees' : 'Shared libraries they see, besides their own'}<WikiHelp label="Shared libraries they see" /></legend>
	{#if libraries.length}
		{@render ticks(libraries, () => access, (ids) => (access = ids))}
	{:else}
		<p class="mt-1 text-xs text-subtle">There are none yet. <a class="text-accent underline" href="{base}/admin/libraries/new">Create one</a>, such as Kids.</p>
	{/if}
</fieldset>
{#if !guest}
	<div class="mt-4">
		<Toggle bind:checked={checkUploads} label="Check their uploads first" {disabled}
			hint="A book they upload waits for a grown-up’s yes before they can see it." />
	</div>
{/if}
{#if !guest && adults.length}
	<fieldset class="mt-4 min-w-0">
		<legend class="text-sm">Who answers when they ask for a book or upload one<WikiHelp label="Who answers when they ask for a book or upload one" /></legend>
		<p class="text-xs text-subtle">Administrators always can.</p>
		{@render ticks(adults, () => approvers, (ids) => (approvers = ids))}
	</fieldset>
{/if}
