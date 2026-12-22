import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './style.css'
const cloud = import.meta.env.MODE === 'public'
createApp(App, { desktop: cloud || import.meta.env.MODE === 'desktop', cloud })
  .use(createPinia())
  .mount('#app')
