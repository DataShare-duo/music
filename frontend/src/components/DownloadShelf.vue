<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'
import { useDownloads, type DownloadTrack } from '../stores/downloads'
import SongDownload from './SongDownload.vue'

type Recording = DownloadTrack & { artist: string }
const downloads = useDownloads()
const recordings = ref<Recording[]>([])
const page = ref(1)
const more = ref(false)
const busy = ref(false)
const error = ref('')
const configured = ref(false)

async function load(next: number) {
  busy.value = true
  error.value = ''
  try {
    const result = await downloads.recordings(next)
    recordings.value = result.recordings ?? []
    page.value = next
    more.value = result.has_more
    configured.value = !!result.configured
  } catch {
    error.value = '暂时无法加载更多录音'
  } finally {
    busy.value = false
  }
}

async function choose() {
  busy.value = true
  if (await downloads.chooseLibrary()) await load(1)
  else busy.value = false
}

const reload = () => void load(1)
onMounted(() => {
  if (downloads.local) window.addEventListener('pywebviewready', reload, { once: true })
  reload()
})
onUnmounted(() => window.removeEventListener('pywebviewready', reload))
</script>

<template>
  <section
    v-if="downloads.local || recordings.length || page > 1"
    class="recordings"
    aria-labelledby="recordings-title"
  >
    <header>
      <h2 id="recordings-title">{{ downloads.local ? '本地曲库' : '可下载录音' }}</h2>
      <button v-if="downloads.local" class="outline" :disabled="busy" @click="choose">
        {{ configured ? '更换或刷新曲库' : '选择本地曲库' }}
      </button>
    </header>
    <p v-if="downloads.local && configured && !recordings.length && !busy && !error">
      该目录没有可读取的音频文件
    </p>
    <ul v-if="recordings.length">
      <li v-for="song in recordings" :key="song.source + ':' + song.source_track_id">
        <div>
          <b>{{ song.title }}</b>
          <small>{{ song.artist }}</small>
        </div>
        <SongDownload :track="song" label />
      </li>
    </ul>
    <p v-if="error" role="status">{{ error }}</p>
    <div v-if="more || page > 1" class="pages">
      <button class="outline" :disabled="page <= 1 || busy" @click="load(page - 1)">
        <ChevronLeft :size="15" />上一页
      </button>
      <button class="outline" :disabled="!more || busy" @click="load(page + 1)">
        下一页<ChevronRight :size="15" />
      </button>
    </div>
  </section>
</template>

<style scoped>
.recordings h2 {
  margin: 0;
  font-size: 18px;
}
.recordings header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 12px;
}
.recordings ul {
  list-style: none;
  padding: 0;
  margin: 0;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: white;
}
.recordings li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 12px;
}
.recordings li + li {
  border-top: 1px solid var(--line);
}
.recordings li div {
  min-width: 0;
  overflow-wrap: anywhere;
}
.recordings small {
  display: block;
  color: #56675d;
}
</style>
