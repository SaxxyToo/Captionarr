import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vite';

const server = { target: 'http://127.0.0.1:8686', changeOrigin: true, headers: { origin: 'http://127.0.0.1:8686' } };

export default defineConfig({
	plugins: [svelte()],
	// A page may load nothing but files of its own, so nothing is put inline.
	build: { assetsInlineLimit: 0, modulePreload: false },
	// "npm run dev" shows the pages while they are written. The data comes from "python3 -m captionarr.web".
	server: { host: '127.0.0.1', proxy: { '/api': server, '/themes.css': server } }
});
