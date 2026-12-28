<script lang="ts">
	import { untrack } from 'svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import ConfigNumber from '$lib/components/admin/config/ConfigNumber.svelte';
	import ConfigSecret from '$lib/components/admin/config/ConfigSecret.svelte';
	import ConfigText from '$lib/components/admin/config/ConfigText.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaSelect from '$lib/components/admin/cwa/CwaSelect.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';

	let { data } = $props();
	const form = new ConfigForm(untrack(() => data.config));
	const rulesOff = $derived(!form.bool('security.password_policy'));
	const limitOff = $derived(!form.bool('security.ratelimiter'));

	const PROTECTION = [
		{ value: '0', label: 'Basic', hint: 'Someone whose network or browser changes stays signed in.' },
		{ value: '1', label: 'Strong', hint: 'Someone whose network or browser changes has to sign in again. Safer against stolen sessions, but phones that switch networks sign in often.' }
	];
</script>

<svelte:head><title>Sign-in security · Admin</title></svelte:head>

<ConfigNotices {form} />

<CwaSection {form} title="Password rules" description="What a new password must contain. Passwords people already have keep working"
	keys={['security.password_policy', 'security.password_min_length', 'security.password_number', 'security.password_lower', 'security.password_upper', 'security.password_character', 'security.password_special']}>
	<CwaToggle {form} key="security.password_policy" label="Check new passwords" />
	<div class="mt-3">
		<ConfigNumber {form} key="security.password_min_length" label="Shortest password" hint="Characters, from 1 to 40." disabled={rulesOff} />
	</div>
	<h3 class="eyebrow mt-5 mb-1">Must contain</h3>
	<div class="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
		<CwaToggle {form} key="security.password_lower" label="A lowercase letter" disabled={rulesOff} />
		<CwaToggle {form} key="security.password_upper" label="An uppercase letter" disabled={rulesOff} />
		<CwaToggle {form} key="security.password_number" label="A number" disabled={rulesOff} />
		<CwaToggle {form} key="security.password_special" label="A symbol" disabled={rulesOff} />
		<CwaToggle {form} key="security.password_character" label="A letter in any script" hint="For Chinese, Japanese and other scripts without upper and lower case." disabled={rulesOff} />
	</div>
</CwaSection>

<CwaSection {form} title="Failed sign-ins" description="Slow down anyone guessing passwords. Saving a change restarts CWA"
	keys={['security.ratelimiter', 'security.limiter_uri', 'security.limiter_options']}>
	<CwaToggle {form} key="security.ratelimiter" label="Limit failed sign-ins" hint="Too many wrong passwords in a row and CWA makes that person wait." />
	<h3 class="eyebrow mt-5 mb-1">Where attempts are counted</h3>
	<p class="mb-3 text-xs text-subtle">CWA keeps count by itself. Leave both empty unless you want it kept on a storage server such as Redis.</p>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<ConfigSecret {form} key="security.limiter_uri" label="Storage address" hint="Such as redis://my-redis:6379." disabled={limitOff} />
		<ConfigText {form} key="security.limiter_options" label="Storage options" mono disabled={limitOff} />
	</div>
</CwaSection>

<CwaSection {form} title="Sessions" description="How closely CWA watches a signed-in session. Saving a change restarts CWA" keys={['security.session_protection']}>
	<div class="max-w-md">
		<CwaSelect {form} key="security.session_protection" label="Session protection" options={PROTECTION} />
	</div>
</CwaSection>
