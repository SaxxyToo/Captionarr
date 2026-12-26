import { mount } from 'svelte';
import App from './App.svelte';
import './app.css';
import { door } from './lib/door.svelte';

door.ask();
mount(App, { target: document.getElementById('app')! });
