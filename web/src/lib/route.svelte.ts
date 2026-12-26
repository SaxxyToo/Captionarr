// Which page is open. The address says it, so back, forward and a reload do what they should.

import { tick } from 'svelte';

class Route {
	path = $state(location.pathname);

	constructor() {
		addEventListener('popstate', () => this.#show());
	}

	/** For the click on a link within the program. Everything else is left to the browser. */
	follow = (event: MouseEvent) => {
		const link = (event.target as Element).closest('a');
		if (!link || link.origin !== location.origin || link.target) return;
		if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
		event.preventDefault();
		if (link.pathname !== location.pathname) history.pushState(null, '', link.pathname);
		this.#show();
	};

	async #show() {
		this.path = location.pathname;
		await tick();
		scrollTo(0, 0);
		document.querySelector('h1')?.focus({ preventScroll: true }); // so that a screen reader says where it is
	}
}

export const route = new Route();
