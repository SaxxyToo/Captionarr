// Puts the chosen theme on the page before it is drawn. The choice stays in this browser.
(() => {
	const system = matchMedia('(prefers-color-scheme: light)');
	const usual = { mode: 'system', dark: 'tokyo-night', light: 'catppuccin-latte' };
	const read = () => {
		try {
			return { ...usual, ...JSON.parse(localStorage.getItem('look') ?? '{}') };
		} catch {
			return usual; // no storage, or something else in it
		}
	};
	const apply = () => {
		const look = read();
		const light = look.mode === 'light' || (look.mode !== 'dark' && system.matches);
		document.documentElement.dataset.theme = light ? look.light : look.dark;
	};
	apply();
	system.addEventListener('change', apply);
	addEventListener('storage', apply); // chosen in another tab
	window.captionarrLook = {
		read,
		choose(change) {
			try {
				localStorage.setItem('look', JSON.stringify({ ...read(), ...change }));
			} catch {
				return false;
			}
			apply();
			return true;
		}
	};
})();
