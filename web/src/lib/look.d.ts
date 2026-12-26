// What public/theme.js offers. It runs before everything else.

interface LookChoice {
	mode: 'system' | 'dark' | 'light';
	dark: string;
	light: string;
}

interface Window {
	captionarrLook: { read(): LookChoice; choose(change: Partial<LookChoice>): boolean };
}
