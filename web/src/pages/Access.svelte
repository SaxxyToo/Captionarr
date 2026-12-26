<script lang="ts">
	import { door, type No } from '../lib/door.svelte';
	import { FILES } from '../lib/words';
	import Sharing from './Sharing.svelte';
	import Trail from './Trail.svelte';

	let no = $state<No | null>(null);
	let busy = $state(false);
	let changed = $state(0);

	async function leave(how: () => Promise<No | null>) {
		busy = true;
		no = await how();
		busy = false;
	}
</script>

<h1 tabindex="-1">Access</h1>
<p class="lead">You are signed in as the administrator. This ends after 7 days without use, and after 30 days in any case.</p>

<ul class="rows panel">
	<li>
		<span><strong>This browser</strong><br /><span class="soft">Other devices stay signed in.</span></span>
		<button class="quiet" disabled={busy} onclick={() => leave(door.signOut)}>Sign out</button>
	</li>
	<li>
		<span><strong>Every device</strong><br /><span class="soft">Do this if a device is lost or somebody else used one.</span></span>
		<button class="quiet" disabled={busy} onclick={() => leave(door.signOutEverywhere)}>Sign out everywhere</button>
	</li>
</ul>
<p class="said" role="alert">{no ? `${no.reason === 'files' ? FILES : 'That did not work.'} You are still signed in.` : ''}</p>

<Sharing onchange={() => changed++} />
<Trail {changed} />

<style>
	ul {
		margin-top: 2rem;
		max-width: 44rem;
	}
	li {
		flex-wrap: wrap;
		justify-content: space-between;
	}
	.said:not(:empty) {
		margin-top: 1rem;
		color: var(--bad);
	}
</style>
