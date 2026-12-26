<script lang="ts">
	import { onMount } from 'svelte';
	import { get, type Choice, type Shares } from '../lib/api';
	import { door, type No } from '../lib/door.svelte';
	import { FILES } from '../lib/words';

	const { onchange }: { onchange: () => void } = $props();
	let choices = $state<Choice[] | null>(null);
	let lost = $state(false);
	let busy = $state(false);
	let asked = $state<string | null>(null); // the one that waits for the password
	let password = $state('');
	let no = $state<No | null>(null);
	let field: HTMLInputElement | undefined = $state();

	const said = $derived.by(() => {
		if (!no) return '';
		if (no.reason === 'password') return 'This is not the password. Nothing was changed.';
		if (no.reason === 'wait') return `Too many tries. Try again in ${no.wait} ${no.wait === 1 ? 'second' : 'seconds'}.`;
		if (no.reason === 'files') return FILES;
		return 'That did not work. Nothing was changed.';
	});

	const show = (now: Shares) => (choices = now.shares);

	onMount(async () => {
		try {
			show(await get<Shares>('sharing'));
		} catch {
			lost = true;
		}
	});

	async function choose(one: Choice, allow: boolean) {
		busy = true;
		no = await door.share(one.id, allow, show);
		busy = false;
		onchange();
		if (no?.reason === 'proof') {
			no = null;
			asked = one.id;
			password = '';
			queueMicrotask(() => field?.focus());
		} else asked = null;
	}

	async function prove(event: SubmitEvent, one: Choice) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		no = await door.prove(password);
		busy = false;
		if (no) {
			field?.focus();
			onchange();
		} else await choose(one, true);
	}
</script>

<section aria-labelledby="sharing">
	<h2 id="sharing">Sharing with other services</h2>
	{#if lost}
		<p class="soft">This could not be read. Load the page again.</p>
	{:else if choices && !choices.length}
		<p class="soft">Nothing about your library leaves this computer. Captionarr has no service to share with yet.</p>
	{:else if choices}
		<p class="soft">Each of these is off until you allow it. Allowing one does not allow another.</p>
		<ul class="rows panel">
			{#each choices as one (one.id)}
				<li>
					<div>
						<strong>{one.recipient}: {one.purpose}</strong>
						<span class={['state', { on: one.allowed }]}>{one.allowed ? 'Allowed' : 'Off'}</span>
						<p class="soft">Sends to {one.address}: {one.sends}</p>
					</div>
					{#if asked !== one.id}
						<button class="quiet" disabled={busy} aria-label="{one.allowed ? 'Stop' : 'Allow'} {one.recipient}: {one.purpose}" onclick={() => choose(one, !one.allowed)}>
							{one.allowed ? 'Stop' : 'Allow'}
						</button>
					{:else}
						<form method="post" onsubmit={(event) => prove(event, one)}>
							<input class="unseen" type="text" name="username" value="administrator" autocomplete="username" readonly tabindex="-1" aria-hidden="true" />
							<label for="again">Your password, to allow this</label>
							<div class="line">
								<input id="again" type="password" bind:this={field} bind:value={password} required autocomplete="current-password" aria-describedby="sharing-said" />
								<button disabled={busy}>Allow</button>
								<button type="button" class="quiet" onclick={() => ((asked = null), (no = null))}>Cancel</button>
							</div>
						</form>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
	<p id="sharing-said" class="said" role="alert">{said}</p>
</section>

<style>
	section {
		margin-top: 2.5rem;
		max-width: 44rem;
	}
	ul {
		margin-top: 0.9rem;
	}
	li {
		flex-wrap: wrap;
		justify-content: space-between;
	}
	li > div {
		flex: 1 1 18rem;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.state {
		margin-left: 0.5rem;
		color: var(--soft);
	}
	.state.on {
		color: var(--text);
		font-weight: 620;
	}
	form {
		flex: 1 1 100%;
	}
	label {
		display: block;
		margin-bottom: 0.35rem;
		font-weight: 620;
	}
	.line {
		display: flex;
		flex-wrap: wrap;
		gap: 0.6rem;
	}
	#again {
		flex: 1 1 12rem;
		min-width: 0;
		min-height: 2.75rem;
		padding: 0 0.8rem;
		border: 1px solid var(--edge);
		border-radius: 8px;
		background: var(--back);
		color: var(--text);
		font: inherit;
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
	.said:not(:empty) {
		margin-top: 0.8rem;
		color: var(--bad);
	}
</style>
