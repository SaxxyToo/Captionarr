<script lang="ts">
	import { door } from './lib/door.svelte';
	import { live } from './lib/live.svelte';
	import { route } from './lib/route.svelte';
	import Access from './pages/Access.svelte';
	import Appearance from './pages/Appearance.svelte';
	import Dashboard from './pages/Dashboard.svelte';
	import Door from './pages/Door.svelte';
	import Library from './pages/Library.svelte';
	import Review from './pages/Review.svelte';

	const PAGES = [
		{ path: '/', name: 'Dashboard', icon: 'M3 9.5 10 3l7 6.5V17h-5v-4.5H8V17H3Z', page: Dashboard },
		{ path: '/library', name: 'Library', icon: 'M3 4h3.6v12H3Zm5.2 0h3.6v12H8.2Zm5.3.6 3-.8 2.4 11.4-3 .8Z', page: Library },
		{ path: '/review', name: 'Review', icon: 'M3 4h14v9.5h-7L6 17v-3.500H3ZM6.5 7.500h7M6.5 10.300h4', page: Review },
		{ path: '/appearance', name: 'Appearance', icon: 'M10 3a7 7 0 1 0 0 14c1.5 0 1.7-1 1.2-2-.6-1.2.1-2.2 1.5-2.200H15a2 2 0 0 0 2-2C17 6.3 14 3 10 3ZM6.5 9.500h0M9 6.500h0M12.8 7h0', page: Appearance }
	];
	const ACCESS = { path: '/access', name: 'Access', page: Access };
	const open = $derived([...PAGES, ACCESS].find((p) => p.path === route.path) ?? PAGES[0]!);
	const waiting = $derived(live.held.length + live.places.length);
	let main: HTMLElement | undefined = $state();
	function skip(event: MouseEvent) {
		event.preventDefault(); // Safari would scroll there and leave the focus behind
		main?.focus();
	}
	const LINK = { starting: 'Connecting', live: 'Up to date', lost: 'Connection lost. Trying again' };
</script>

<svelte:head>{#if door.state === 'in'}<title>{open.name} · Captionarr</title>{/if}</svelte:head>

{#if door.state === 'setup' || door.state === 'sign_in'}
	{#key door.state}<Door first={door.state === 'setup'} />{/key}
{:else if door.state === 'silent'}
	<p class="silent" role="alert">Captionarr does not answer. Trying again.</p>
{:else if door.state === 'in'}
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -- it only watches its links -->
<div class="frame" onclick={route.follow}>
	<a class="skip" href="#content" onclick={skip}>Skip to the content</a>
	<header>
		<p class="name">Captionarr</p>
		<nav aria-label="Pages">
			<ul>
				{#each PAGES as { path, name, icon } (path)}
					<li>
						<a href={path} aria-current={open.path === path ? 'page' : undefined}>
							<svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true"><path d={icon} /></svg>
							<span>{name}</span>
							{#if path === '/review' && waiting}
								<span class="count" aria-label="{waiting} open">{waiting}{live.moreToReview ? '+' : ''}</span>
							{/if}
						</a>
					</li>
				{/each}
			</ul>
		</nav>
		<div class="foot">
			<p class="link {live.link}" role="status"><i></i>{LINK[live.link]}</p>
			<a href="/access" aria-current={open === ACCESS ? 'page' : undefined}>Access</a>
		</div>
	</header>
	<main id="content" tabindex="-1" bind:this={main}>
		{#if door.madeUp}<p class="made-up">Everything here is made up. Start Captionarr with <code>--state</code> to see your own library.</p>{/if}
		<open.page />
	</main>
</div>
{/if}

<style>
	.frame {
		display: grid;
		grid-template-columns: 14.5rem minmax(0, 1fr);
		min-height: 100vh;
	}
	header {
		position: sticky;
		top: 0;
		height: 100vh;
		display: flex;
		flex-direction: column;
		gap: 1.5rem;
		padding: 1.5rem 0.9rem;
		background: var(--panel);
		border-right: 1px solid var(--line);
	}
	.name {
		padding: 0 0.7rem;
		font-weight: 720;
		font-size: 1.15rem;
		letter-spacing: -0.02em;
	}
	nav li + li {
		margin-top: 0.2rem;
	}
	nav a {
		display: flex;
		align-items: center;
		gap: 0.7rem;
		min-height: 2.75rem;
		padding: 0 0.7rem;
		border-radius: 8px;
		color: var(--soft);
		text-decoration: none;
	}
	nav a:hover {
		color: var(--text);
		background: var(--raised);
	}
	nav a[aria-current] {
		color: var(--text);
		background: var(--raised);
		font-weight: 620;
	}
	nav a[aria-current] svg {
		color: var(--accent);
	}
	nav svg {
		flex: none;
		fill: none;
		stroke: currentColor;
		stroke-width: 1.5;
		stroke-linejoin: round;
		stroke-linecap: round;
	}
	.count {
		margin-left: auto;
		min-width: 1.5rem;
		padding: 0 0.4rem;
		border-radius: 99px;
		background: var(--fill);
		color: var(--on-fill);
		font-size: 0.8rem;
		font-weight: 650;
		line-height: 1.5rem;
		text-align: center;
	}
	.foot {
		margin-top: auto;
		padding: 0 0.7rem;
	}
	.foot a {
		display: inline-flex;
		align-items: center;
		min-height: 2.75rem;
		font-size: 0.85rem;
		color: var(--soft);
	}
	.foot a[aria-current],
	.foot a:hover {
		color: var(--text);
	}
	.silent {
		padding: clamp(2rem, 20vh, 12rem) 1rem;
		text-align: center;
	}
	.link {
		display: flex;
		align-items: baseline;
		gap: 0.55rem;
		font-size: 0.85rem;
		color: var(--soft);
	}
	.link i {
		flex: none;
		width: 0.55rem;
		height: 0.55rem;
		border-radius: 50%;
		border: 2px solid var(--soft);
	}
	.link.live i {
		background: var(--good);
		border-color: var(--good);
	}
	.link.lost {
		color: var(--bad);
	}
	.link.lost i {
		border-color: var(--bad);
		border-radius: 0;
	}
	main {
		width: 100%;
		max-width: 68rem;
		padding: 1.5rem clamp(1rem, 4vw, 3rem) 4rem;
	}
	main:focus {
		outline: none;
	}
	.made-up {
		margin-bottom: 2rem;
		font-size: 0.85rem;
		color: var(--soft);
	}
	.skip {
		position: fixed;
		z-index: 2;
		top: 0.5rem;
		left: 0.5rem;
		padding: 0.6rem 1rem;
		border-radius: 8px;
		background: var(--fill);
		color: var(--on-fill);
	}
	.skip:not(:focus) {
		transform: translateY(-200%);
	}

	@media (max-width: 46rem) {
		.frame {
			display: block;
			padding-bottom: 4.5rem;
		}
		header {
			position: static;
			height: auto;
			flex-direction: row;
			align-items: center;
			justify-content: space-between;
			gap: 1rem;
			padding: 0.7rem 1rem;
			border-right: 0;
			border-bottom: 1px solid var(--line);
		}
		.name,
		.foot {
			padding: 0;
			margin: 0;
		}
		.foot {
			display: flex;
			align-items: center;
			gap: 1rem;
		}
		nav {
			position: fixed;
			z-index: 1;
			inset: auto 0 0;
			background: var(--panel);
			border-top: 1px solid var(--line);
			padding: 0.3rem 0.3rem max(0.3rem, env(safe-area-inset-bottom));
		}
		nav ul {
			display: grid;
			grid-template-columns: repeat(4, 1fr);
		}
		nav li + li {
			margin: 0;
		}
		nav a {
			position: relative;
			flex-direction: column;
			justify-content: center;
			gap: 0.1rem;
			min-height: 3.3rem;
			padding: 0;
			font-size: 0.75rem;
		}
		.count {
			position: absolute;
			top: 0.1rem;
			left: calc(50% + 0.4rem);
			min-width: 1.2rem;
			font-size: 0.7rem;
			line-height: 1.2rem;
		}
		main {
			padding-top: 1rem;
		}
		.made-up {
			margin-bottom: 1.25rem;
		}
	}
</style>
