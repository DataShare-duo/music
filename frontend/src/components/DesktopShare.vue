<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Copy, Link2, Play, X } from 'lucide-vue-next'
import { type Song } from '../api'
import { readShareCode, restoreSong, shareCode, songKey, type SavedSong } from '../desktop-songs'
import { usePlayer } from '../stores/player'
import Cover from './Cover.vue'
import SongDownload from './SongDownload.vue'

const props = defineProps<{ song: SavedSong | null; wide?: boolean }>()
const emit = defineEmits<{ close: []; played: [] }>()
const player = usePlayer()
const field = ref<HTMLTextAreaElement>()
const pasted = ref('')
const incoming = ref<SavedSong>()
const resolved = ref<Song>()
const status = ref('')
const loading = ref(false)
const starting = ref(false)
const code = computed(() => (props.song ? shareCode(props.song) : ''))
let controller: AbortController | null = null
onMounted(() => {
  field.value?.focus()
  if (props.song) field.value?.select()
})
onUnmounted(() => controller?.abort())

async function copy() {
  try {
    await navigator.clipboard.writeText(code.value)
    status.value = '已复制分享码'
  } catch {
    field.value?.select()
    status.value = '请按 Ctrl+C 复制选中的分享码'
  }
}

async function play(automatic = false) {
  const song = resolved.value
  if (!song || starting.value) return
  starting.value = true
  status.value = '正在获取可播放音源…'
  try {
    if (!player.current || songKey(player.current) !== songKey(song) || player.failed)
      await player.play(song, [song], undefined, automatic)
    else if (!player.playing && !player.loading) await player.toggle()
    if (player.failed || player.needsGesture) status.value = player.message
    else if (player.playing) emit('played')
    else status.value = player.message || '点击播放分享歌曲'
  } finally {
    starting.value = false
  }
}

function clearResult() {
  incoming.value = undefined
  resolved.value = undefined
  status.value = ''
}

async function open() {
  const saved = readShareCode(pasted.value)
  if (!saved) {
    status.value = '分享码无效，请粘贴好友发来的听见分享码'
    return
  }
  controller?.abort()
  const request = new AbortController()
  controller = request
  incoming.value = saved
  resolved.value = undefined
  loading.value = true
  status.value = '正在查找分享歌曲…'
  try {
    resolved.value = await restoreSong(
      saved,
      request.signal,
      (value) => (status.value = value),
      true,
    )
    if (request.signal.aborted) return
    if (player.current && songKey(player.current) === songKey(saved) && !player.failed)
      status.value = '这首歌已在播放器中'
    else if (player.playing || player.loading || player.continuing)
      status.value = '已保留当前播放，点击可切换到分享歌曲'
    else await play(true)
  } catch (error) {
    if (!request.signal.aborted) status.value = (error as Error).message
  } finally {
    if (controller === request) loading.value = false
  }
}
</script>

<template>
  <div
    class="modal desktop-share"
    :class="{ 'share-wide': wide }"
    @click.self="emit('close')"
    @keydown.esc.stop="emit('close')"
  >
    <section role="dialog" aria-modal="true" :aria-label="song ? '分享歌曲' : '打开分享'">
      <button class="close" aria-label="关闭分享" @click="emit('close')"><X /></button>
      <span class="modal-mark"><Link2 /></span>
      <h2>{{ song ? '分享歌曲' : '打开分享' }}</h2>
      <template v-if="song">
        <p>{{ song.title }} · {{ song.artist }}</p>
        <textarea ref="field" :value="code" readonly rows="3" aria-label="歌曲分享码" />
        <p>好友可以在网页版或桌面版的「打开分享」里粘贴播放</p>
        <button class="primary" @click="copy"><Copy :size="16" />复制分享码</button>
        <SongDownload :track="song" label />
      </template>
      <form v-else @submit.prevent="open">
        <textarea
          ref="field"
          v-model="pasted"
          :rows="wide ? 5 : 3"
          maxlength="8192"
          aria-label="粘贴分享码"
          placeholder="粘贴歌曲分享码"
          :disabled="loading || starting"
          @input="clearResult"
        />
        <div v-if="incoming" class="shared-track">
          <Cover
            :url="resolved?.cover_url || incoming.cover_url"
            :title="resolved?.title || incoming.title"
          />
          <div>
            <b>{{ resolved?.title || incoming.title }}</b
            ><small>{{ resolved?.artist || incoming.artist }}</small>
          </div>
        </div>
        <button v-if="resolved" class="primary" type="button" :disabled="starting" @click="play()">
          <Play :size="16" />{{ starting ? '正在获取音源' : '播放分享歌曲' }}
        </button>
        <button v-else class="primary" type="submit" :disabled="loading || !pasted.trim()">
          {{ loading ? '正在查找' : incoming ? '重试打开' : '打开歌曲' }}
        </button>
        <SongDownload v-if="incoming" :track="resolved || incoming" label />
      </form>
      <p v-if="status" role="status">{{ status }}</p>
    </section>
  </div>
</template>

<style scoped>
.desktop-share {
  z-index: 40;
}
.share-wide > section {
  width: min(100%, 660px);
  max-width: none;
  max-height: min(88dvh, 700px);
  overflow: auto;
  padding: clamp(20px, 5vw, 38px);
}
.share-wide textarea {
  font-size: 0.875rem;
  line-height: 1.55;
}
textarea {
  width: 100%;
  resize: vertical;
  margin-block: 12px;
  padding: 10px 12px;
  font: inherit;
  border: 1px solid #bdcfc4;
  border-radius: 8px;
  background: #f8fbf9;
  color: #20483b;
}
.shared-track {
  display: flex;
  align-items: center;
  gap: 14px;
  text-align: left;
  margin-bottom: 12px;
}
.shared-track :deep(img) {
  width: 52px;
  height: 52px;
  border-radius: 7px;
  object-fit: cover;
  flex: none;
}
.shared-track small {
  display: block;
  margin-top: 4px;
}
</style>
