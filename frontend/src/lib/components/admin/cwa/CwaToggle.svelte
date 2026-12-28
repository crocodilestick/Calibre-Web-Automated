<script lang="ts">
	import type { SettingsForm } from '$lib/settings-form';
	import Toggle from '../Toggle.svelte';

	let { form, key, label, hint = '', disabled = false }: { form: SettingsForm; key: string; label: string; hint?: string; disabled?: boolean } = $props();
</script>

<Toggle bind:checked={() => form.bool(key), (c) => form.set(key, c)} {label} {hint} {disabled} />
