<script lang="ts">
	import { onMount } from 'svelte';
	import { door, type No } from '../lib/door.svelte';
	import { FILES } from '../lib/words';

	const { first }: { first: boolean } = $props();
	const LEAST = 12;
	let code = $state('');
	let password = $state('');
	let shown = $state(false);
	let busy = $state(false);
	let no = $state<No | null>(null);
	let heading: HTMLElement;
	let secret: HTMLInputElement | undefined = $state();
	let codeField: HTMLInputElement | undefined = $state();
	let timer: ReturnType<typeof setTimeout> | undefined;

	const SAYS: Record<string, string> = {
		code: 'This code is wrong, was used already or is older than an hour. Take the last one from the log.',
		short: `This password is too short. It needs at least ${LEAST} characters.`,
		long: 'This password is too long. It may have 1,024 characters.',
		password: 'This is not the password.',
		files: FILES,
		silent: 'Captionarr does not answer. Try again in a moment.'
	};
	const said = $derived(
		no && (no.reason === 'wait'
			? `Too many tries. The next one is possible in ${no.wait} ${no.wait === 1 ? 'second' : 'seconds'}.`
			: (SAYS[no.reason] ?? 'That did not work. Try again.'))
	);

	onMount(() => {
		heading.focus();
		return () => clearTimeout(timer);
	});

	async function send(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		no = null;
		const answer = first ? await door.setUp(code, password) : await door.signIn(password);
		no = answer;
		if (answer?.reason === 'wait') {
			timer = setTimeout(() => {
				busy = false;
				no = null;
			}, answer.wait * 1000);
			return;
		}
		busy = false;
		if (answer?.reason === 'code') codeField?.focus();
		else if (answer) secret?.focus(); // the form is gone if somebody else was faster
	}
</script>

<svelte:head><title>{first ? 'Set up' : 'Sign in'} · Captionarr</title></svelte:head>

<main>
	<p class="name">Captionarr</p>
	<h1 tabindex="-1" bind:this={heading}>{first ? 'Choose a password' : 'Sign in'}</h1>
	{#if first}
		<p class="lead">Only the person who runs Captionarr can do this. The setup code is in its log, and it works for one hour.</p>
	{/if}
	<form method="post" onsubmit={send}>
		{#if first}
			<label for="code">Setup code</label>
			<input id="code" class="code" bind:this={codeField} bind:value={code} required autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="ABCD-EFGH-JKMN-PQRS" aria-describedby="said" aria-invalid={no?.reason === 'code'} />
		{/if}
		<!-- A password manager keeps a password under a name. There is only one person here, so it is always this one. -->
		<input class="unseen" type="text" name="username" value="administrator" autocomplete="username" readonly tabindex="-1" aria-hidden="true" />
		<label for="password">Password</label>
		<input id="password" name="password" bind:this={secret} bind:value={password} type={shown ? 'text' : 'password'} required autocomplete={first ? 'new-password' : 'current-password'} autocapitalize="none" spellcheck="false" aria-describedby={first ? 'rule said' : 'said'} aria-invalid={!!no && ['password', 'short', 'long'].includes(no.reason)} />
		{#if first}<p id="rule" class="soft">At least {LEAST} characters. A few words in a row are easy to remember.</p>{/if}
		<label class="show"><input type="checkbox" bind:checked={shown} />Show the password</label>
		<p id="said" class="said" role="alert">{said ?? ''}</p>
		<button disabled={busy}>{first ? 'Set up Captionarr' : 'Sign in'}</button>
	</form>
	{#if !first}
		<details>
			<summary>Forgotten the password?</summary>
			<p class="soft">
				On the computer that runs Captionarr, call <code>python3 -m captionarr.access FOLDER reset</code> with the folder that
				holds its data. It prints a new setup code and signs everybody out. The library stays as it is.
			</p>
		</details>
	{/if}
</main>

<style>
	main {
		width: min(100%, 26rem);
		margin: 0 auto;
		padding: clamp(2rem, 14vh, 9rem) 1rem 3rem;
	}
	.name {
		margin-bottom: 1.5rem;
		font-weight: 720;
		font-size: 1.15rem;
		letter-spacing: -0.02em;
	}
	form {
		margin-top: 1.5rem;
	}
	label {
		display: block;
		margin: 1.1rem 0 0.35rem;
		font-weight: 620;
	}
	input:not([type='checkbox'], .unseen) {
		width: 100%;
		min-height: 2.75rem;
		padding: 0 0.8rem;
		border: 1px solid var(--edge);
		border-radius: 8px;
		background: var(--panel);
		color: var(--text);
		font: inherit;
	}
	input::placeholder {
		color: var(--soft);
		opacity: 1;
	}
	input[aria-invalid='true'] {
		border-color: var(--bad);
	}
	.code {
		text-transform: uppercase;
		font-variant-numeric: tabular-nums;
		letter-spacing: 0.04em;
	}
	#rule {
		margin-top: 0.4rem;
		font-size: 0.9rem;
	}
	.show {
		display: inline-flex;
		align-items: center;
		gap: 0.5rem;
		min-height: 2.75rem;
		margin: 0.3rem 0 0;
		font-weight: 400;
	}
	.said:not(:empty) {
		margin: 0.4rem 0 1rem;
		color: var(--bad);
	}
	button {
		width: 100%;
	}
	details {
		margin-top: 1.5rem;
	}
	summary {
		min-height: 2.75rem;
		align-content: center;
		cursor: pointer;
		color: var(--soft);
	}
	code {
		overflow-wrap: anywhere;
		color: var(--text);
	}
	.unseen {
		position: absolute;
		width: 1px;
		height: 1px;
		padding: 0;
		border: 0;
		opacity: 0;
		pointer-events: none;
	}
</style>
