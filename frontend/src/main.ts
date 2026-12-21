import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './style.css'
createApp(App, { desktop: import.meta.env.MODE === 'desktop' })
  .use(createPinia())
  .mount('#app')
