<script lang="ts">
	// A user's profile picture with change and remove for admins (classic user_profiles.json).
	// username "me" targets the signed-in user; any other name needs the admin role server-side.
	import { AVATAR_EVENT, avatars } from '$api';
	import { Task } from '$lib/task.svelte';

	let {
		username,
		name,
		image = $bindable<string | null>(null),
		canEdit = false,
		self = false,
		size = 'lg'
	}: {
		username: string;
		name: string;
		image?: string | null;
		canEdit?: boolean;
		/** The picture belongs to the signed-in user, so the sidebar should refresh. */
		self?: boolean;
		size?: 'md' | 'lg';
	} = $props();

	const pic = new Task();
	const box = $derived(size === 'lg' ? 'h-16 w-16 sm:h-20 sm:w-20 text-3xl' : 'h-12 w-12 text-2xl');

	function changed(next: string | null) {
		image = next;
		if (self) window.dispatchEvent(new Event(AVATAR_EVENT));
	}

	/** Square-crop and shrink to 200×200 as the classic page does, then save. */
	async function pick(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		const saved = await pic.run(async () => {
			const img = await createImageBitmap(file);
			const side = Math.min(img.width, img.height);
			const canvas = document.createElement('canvas');
			canvas.width = canvas.height = 200;
			canvas.getContext('2d')!.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, 200, 200);
			return avatars.set(username, canvas.toDataURL('image/jpeg', 0.9));
		});
		if (saved) changed(saved.image);
	}

	async function remove() {
		const ok = await pic.run(() => avatars.remove(username).then(() => true));
		if (ok) changed(null);
	}
</script>

<div class="flex shrink-0 flex-col items-center gap-1">
	<label class="relative {canEdit ? 'cursor-pointer' : ''}" title={canEdit ? 'Change profile picture' : undefined}>
		{#if image}
			<img src={image} alt="Profile picture of {name}" class="{box} rounded-full object-cover ring-2 ring-accent/60" />
		{:else}
			<span class="{box} flex items-center justify-center rounded-full bg-surface-2 font-serif text-accent ring-1 ring-line" aria-hidden="true">{name.slice(0, 1).toUpperCase()}</span>
		{/if}
		{#if canEdit}
			<span class="absolute -bottom-1 left-1/2 -translate-x-1/2 rounded-full whitespace-nowrap bg-accent px-1.5 text-[0.65rem] font-semibold text-bg">{pic.busy ? '…' : 'Edit'}</span>
			<input type="file" accept="image/png,image/jpeg" class="sr-only" onchange={pick} disabled={pic.busy} aria-label="Upload a profile picture" />
		{/if}
	</label>
	{#if canEdit && image}
		<button type="button" class="text-[0.7rem] text-subtle hover:text-danger" onclick={remove} disabled={pic.busy}>Remove</button>
	{/if}
	{#if pic.error}<p class="max-w-32 text-center text-xs text-danger" role="alert">{pic.error}</p>{/if}
</div>
