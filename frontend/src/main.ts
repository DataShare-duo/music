import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './style.css'
const local = import.meta.env.MODE === 'desktop'
const cloud = import.meta.env.MODE === 'public' || local
createApp(App, { desktop: cloud, cloud, local }).use(createPinia()).mount('#app')
