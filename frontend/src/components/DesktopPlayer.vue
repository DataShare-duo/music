<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  ChevronDown,
  Heart,
  ListMusic,
  LoaderCircle,
  Music2,
  Pause,
  Play,
  Share2,
  SkipBack,
  SkipForward,
  Star,
  X,
} from 'lucide-vue-next'
import { api, sourceNames, time, type Song, type Source } from '../api'
import { sameSong, songKey } from '../desktop-songs'
import { usePersonal, type MarkKind } from '../stores/personal'
import { usePlayer } from '../stores/player'
import Cover from './Cover.vue'
import SongDownload from './SongDownload.vue'

const emit = defineEmits<{ close: []; share: []; personal: [] }>()
const player = usePlayer()
const personal = usePersonal()
const dialog = ref<HTMLElement>()
const lyricBox = ref<HTMLElement>()
const queueBox = ref<HTMLElement>()
const queueOpen = ref(false)
const lyricsVisible = ref(false)
const following = ref(true)
const song = computed(() => player.current)
const source = computed(
  () => player.session?.play_source_name || (song.value ? sourceNames[song.value.source] : ''),
)
const marks = [
  { kind: 'favorite', label: '收藏', icon: Star },
  { kind: 'like', label: '喜欢', icon: Heart },
] as const

interface Lyrics {
  status: 'synced' | 'plain' | 'unavailable' | 'instrumental' | 'error'
  source: Source
  source_name: string
  lines: Array<{ time_ms: number; text: string }>
  plain_text: string
  message: string
  retry_after: number
}
const lyrics = ref<Lyrics>()
const lyricBusy = ref(false)
const lyricError = ref('')
const lyricCooling = ref(false)
let lyricRequest: AbortController | null = null
let retryTimer: ReturnType<typeof setTimeout> | undefined
const lines = computed(() => lyrics.value?.lines || [])
const lineIndex = computed(() => {
  const position = player.position * 1000
  let index = -1
  for (const line of lines.value) {
    if (line.time_ms > position) break
    index++
  }
  return index
})
const preview = computed(() => {
  if (lyrics.value?.status === 'synced') {
    const index = Math.max(0, lineIndex.value)
    return lines.value.slice(index, index + 2).map((line) => line.text)
  }
  if (lyrics.value?.status === 'plain') return lyrics.value.plain_text.split('\n').slice(0, 2)
  return [
    lyricBusy.value
      ? '正在加载歌词…'
      : lyrics.value?.message || lyricError.value || '播放后加载歌词',
  ]
})

async function loadLyrics() {
  lyricRequest?.abort()
  clearTimeout(retryTimer)
  lyricCooling.value = false
  lyricBusy.value = false
  lyrics.value = undefined
  lyricError.value = ''
  following.value = true
  const id = player.session?.id
  if (!id) return
  const request = new AbortController()
  lyricRequest = request
  lyricBusy.value = true
  try {
    const response = await api<Lyrics>('/desktop/playbacks/' + id + '/lyrics', {
      signal: request.signal,
    })
    if (request.signal.aborted) return
    lyrics.value = response
    lyricCooling.value = response.retry_after > 0
    if (lyricCooling.value)
      retryTimer = setTimeout(() => (lyricCooling.value = false), response.retry_after * 1000)
  } catch (error) {
    if (!request.signal.aborted) lyricError.value = (error as Error).message
  } finally {
    if (!request.signal.aborted) lyricBusy.value = false
  }
}
watch(() => [player.session?.id, player.session?.link_version], loadLyrics, { immediate: true })

function centerLyrics() {
  if (!lyricsVisible.value || !following.value || shifting.value) return
  const area = lyricBox.value
  const row = area?.querySelector<HTMLElement>('[aria-current="true"]')
  if (area && row)
    area.scrollTo({
      top: row.offsetTop - (area.clientHeight - row.offsetHeight) / 2,
      behavior: 'smooth',
    })
}
watch([lineIndex, lines, lyricsVisible, following], () => void nextTick(centerLyrics))

function showQueue() {
  cancelSwipe()
  queueOpen.value = true
  void nextTick(() =>
    queueBox.value?.querySelector('[aria-current="true"]')?.scrollIntoView({ block: 'nearest' }),
  )
}
function selectQueueSong(next: Song) {
  queueOpen.value = false
  cancelSwipe()
  if (!sameSong(next, song.value)) void player.play(next)
}
function toggleLyrics() {
  cancelSwipe()
  lyricsVisible.value = !lyricsVisible.value
  if (lyricsVisible.value) following.value = true
}
function mark(kind: MarkKind) {
  if (!song.value) return
  if (!personal.active) emit('personal')
  else void personal.mark(kind, song.value)
}
function change(direction: number) {
  cancelSwipe()
  void player.next(direction)
}
function togglePlayback() {
  cancelSwipe()
  void player.toggle()
}

// Artwork and track details accept vertical touch or mouse drags.
const offset = ref(0)
const opacity = ref(1)
const transitionMs = ref(0)
const shifting = ref(false)
let gesture: { id: number; x: number; y: number; at: number } | null = null
let shiftTimer: ReturnType<typeof setTimeout> | undefined
let shiftToken = 0
let ownSong: string | undefined

function cancelSwipe() {
  gesture = null
  shiftToken++
  clearTimeout(shiftTimer)
  transitionMs.value = 180
  offset.value = 0
  opacity.value = 1
  shifting.value = false
}
function swipeStart(event: PointerEvent) {
  if (!event.isPrimary) {
    cancelSwipe()
    return
  }
  if (event.button !== 0 || player.loading || shifting.value || queueOpen.value || !song.value)
    return
  gesture = { id: event.pointerId, x: event.clientX, y: event.clientY, at: event.timeStamp }
  transitionMs.value = 0
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}
function swipeMove(event: PointerEvent) {
  if (!gesture || event.pointerId !== gesture.id) return
  const dy = event.clientY - gesture.y
  const dx = Math.abs(event.clientX - gesture.x)
  if (event.timeStamp - gesture.at > 900 || (dx > 36 && dx > Math.abs(dy) * 1.2)) {
    cancelSwipe()
    return
  }
  if (Math.abs(dy) >= dx * 1.5) offset.value = Math.max(-96, Math.min(96, dy * 0.65))
}
function swipeEnd(event: PointerEvent) {
  if (!gesture || event.pointerId !== gesture.id) return
  const dy = event.clientY - gesture.y
  const dx = Math.abs(event.clientX - gesture.x)
  const elapsed = event.timeStamp - gesture.at
  gesture = null
  if (elapsed > 900 || Math.abs(dy) < 56 || Math.abs(dy) < dx * 1.5 || player.loading) {
    cancelSwipe()
    return
  }
  const current = song.value
  const list = player.queue
  const index = list.findIndex((item) => sameSong(item, current))
  const direction = dy < 0 ? 1 : -1
  const target = list[(index + direction + list.length) % list.length]
  if (!current || !target || sameSong(target, current)) {
    cancelSwipe()
    return
  }
  const token = ++shiftToken
  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  shifting.value = true
  transitionMs.value = reduce ? 0 : 140
  offset.value = -direction * 120
  opacity.value = 0
  shiftTimer = setTimeout(() => {
    if (
      token !== shiftToken ||
      !sameSong(current, song.value) ||
      !player.queue.some((item) => sameSong(item, target))
    ) {
      cancelSwipe()
      return
    }
    ownSong = songKey(target)
    transitionMs.value = 0
    offset.value = direction * 120
    void player.play(target)
    void nextTick(() =>
      requestAnimationFrame(() => {
        if (shiftToken !== token) return
        transitionMs.value = reduce ? 0 : 220
        offset.value = 0
        opacity.value = 1
        shiftTimer = setTimeout(() => {
          if (shiftToken === token) {
            shifting.value = false
            centerLyrics()
          }
        }, transitionMs.value)
      }),
    )
  }, transitionMs.value)
}
watch(
  () => song.value && songKey(song.value),
  (key) => {
    if (key === ownSong && ownSong !== undefined) ownSong = undefined
    else cancelSwipe()
  },
)
function handleVisibility() {
  if (document.hidden) cancelSwipe()
}
function keyboard(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.stopPropagation()
    if (queueOpen.value) queueOpen.value = false
    else emit('close')
  } else if (
    event.target === dialog.value &&
    ['ArrowLeft', 'ArrowRight', ' '].includes(event.key)
  ) {
    event.preventDefault()
    if (event.key === ' ') togglePlayback()
    else change(event.key === 'ArrowLeft' ? -1 : 1)
  }
}
onMounted(() => {
  dialog.value?.focus()
  document.addEventListener('visibilitychange', handleVisibility)
})
onUnmounted(() => {
  document.removeEventListener('visibilitychange', handleVisibility)
  lyricRequest?.abort()
  clearTimeout(retryTimer)
  cancelSwipe()
})
</script>

<template>
  <section
    ref="dialog"
    class="immersive"
    tabindex="-1"
    role="dialog"
    aria-modal="true"
    aria-label="沉浸播放器"
    @keydown="keyboard"
  >
    <div v-if="song?.cover_url" class="immersive-background" aria-hidden="true">
      <Cover :url="song.cover_url" title="" />
    </div>
    <div class="immersive-content">
      <header>
        <button class="icon-control collapse-player" aria-label="收起播放器" @click="emit('close')">
          <ChevronDown :size="26" />
        </button>
        <span>{{ source || '听见音乐' }}</span>
      </header>
      <div
        class="moving-track"
        :style="{
          transform: 'translateY(' + offset + 'px)',
          opacity,
          transitionDuration: transitionMs + 'ms',
        }"
      >
        <div
          v-if="!lyricsVisible"
          class="art-stage swipe-area"
          @pointerdown="swipeStart"
          @pointermove="swipeMove"
          @pointerup="swipeEnd"
          @pointercancel="cancelSwipe"
        >
          <Cover v-if="song" :url="song.cover_url" :title="song.title" />
          <div v-else class="empty-cover"><Music2 :size="70" /></div>
          <div class="lyric-preview">
            <p v-for="(line, index) in preview" :key="index">{{ line }}</p>
          </div>
        </div>
        <div v-else class="lyrics-pane" aria-label="歌曲歌词">
          <div
            v-if="lyrics?.status === 'synced'"
            ref="lyricBox"
            class="lyric-roll"
            tabindex="0"
            @wheel="following = false"
            @pointerdown="following = false"
            @keydown.up="following = false"
            @keydown.down="following = false"
          >
            <p v-for="(line, index) in lines" :key="index" :aria-current="index === lineIndex">
              {{ line.text }}
            </p>
          </div>
          <div v-else-if="lyrics?.status === 'plain'" class="lyric-roll plain-lyrics">
            {{ lyrics.plain_text }}
          </div>
          <div v-else class="lyrics-state">
            <LoaderCircle v-if="lyricBusy" class="spin" :size="22" />
            <p>{{ preview[0] }}</p>
            <button
              v-if="lyricError || lyrics?.status === 'error'"
              class="text-control"
              :disabled="lyricCooling || lyricBusy"
              @click="loadLyrics"
            >
              {{ lyricCooling ? '稍后可重试' : '重试获取歌词' }}
            </button>
          </div>
          <button
            v-if="lyrics?.status === 'synced' && !following"
            class="follow text-control"
            @click="following = true"
          >
            回到当前歌词
          </button>
        </div>
        <div
          class="track-info swipe-area"
          @pointerdown="swipeStart"
          @pointermove="swipeMove"
          @pointerup="swipeEnd"
          @pointercancel="cancelSwipe"
        >
          <h2>{{ song?.title || '选择一首歌曲' }}</h2>
          <p>{{ song?.artist || '听见 · 音乐空间' }}</p>
          <small v-if="player.queue.length > 1">上划下一首 · 下划上一首</small>
        </div>
      </div>

      <div class="track-actions">
        <button
          v-for="entry in marks"
          :key="entry.kind"
          class="text-control"
          :class="{ [entry.kind + '-selected']: song && personal.marked(entry.kind, song) }"
          :aria-pressed="song ? personal.marked(entry.kind, song) : false"
          :aria-label="
            (song && personal.marked(entry.kind, song) ? '取消' : '') + entry.label + '歌曲'
          "
          :disabled="!song || personal.marksPending.has(entry.kind + ':' + songKey(song))"
          @click="mark(entry.kind)"
        >
          <component
            :is="entry.icon"
            :size="22"
            :fill="song && personal.marked(entry.kind, song) ? 'currentColor' : 'none'"
          />{{ entry.label }}
        </button>
        <button class="text-control" :disabled="!song" @click="emit('share')">
          <Share2 :size="22" />分享歌曲
        </button>
        <SongDownload v-if="song" :track="song" label />
      </div>
      <div class="immersive-progress">
        <span>{{ time(player.position) }}</span>
        <input
          type="range"
          aria-label="沉浸播放进度"
          min="0"
          :max="player.duration || 1"
          step=".1"
          :value="player.position"
          :disabled="!player.seekable"
          @pointerdown="cancelSwipe"
          @change="player.seek(Number(($event.target as HTMLInputElement).value))"
        />
        <span>{{ time(player.duration) }}</span>
      </div>
      <div class="immersive-controls">
        <button class="text-control lyric-toggle" :disabled="!song" @click="toggleLyrics">
          <span>词</span>{{ lyricsVisible ? '封面' : '歌词' }}
        </button>
        <button class="icon-control" aria-label="沉浸上一首" :disabled="!song" @click="change(-1)">
          <SkipBack />
        </button>
        <button
          class="icon-control primary-control"
          :disabled="
            (!song && !player.resumeContinuation) || (player.loading && !player.continuing)
          "
          :aria-label="player.continuing ? '暂停自动续播' : player.playing ? '暂停' : '播放'"
          @click="togglePlayback"
        >
          <Pause v-if="player.playing || player.continuing" :size="27" fill="currentColor" />
          <LoaderCircle v-else-if="player.loading" :size="27" class="spin" />
          <Play v-else :size="27" fill="currentColor" />
        </button>
        <button class="icon-control" aria-label="沉浸下一首" :disabled="!song" @click="change(1)">
          <SkipForward />
        </button>
        <button class="text-control" @click="showQueue"><ListMusic :size="23" />此刻歌单</button>
      </div>
      <p class="immersive-status" role="status">{{ personal.error || player.message }}</p>
    </div>

    <div v-if="queueOpen" class="queue-overlay" @click.self="queueOpen = false">
      <section class="queue-panel" role="dialog" aria-modal="true" aria-label="此刻歌单">
        <header>
          <h2>
            此刻歌单 <small>{{ player.queue.length }} 首</small>
          </h2>
          <button class="icon-control" aria-label="关闭此刻歌单" @click="queueOpen = false">
            <X />
          </button>
        </header>
        <div ref="queueBox" class="queue-scroll">
          <p v-if="!player.queue.length">当前没有歌曲</p>
          <div v-for="item in player.queue" :key="item.id || songKey(item)" class="queue-entry">
            <button
              class="queue-row"
              :aria-current="sameSong(item, song)"
              @click="selectQueueSong(item)"
            >
              <Cover :url="item.cover_url" :title="item.title" />
              <span
                ><strong>{{ item.title }}</strong
                ><small>{{ item.artist }}</small></span
              >
              <span v-if="sameSong(item, song)">当前歌曲</span>
              <Play v-else :size="16" />
            </button>
            <SongDownload :track="item" />
          </div>
        </div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.immersive {
  position: fixed;
  inset: 0;
  z-index: 25;
  overflow-y: auto;
  background: #17352d;
  color: #fff;
  isolation: isolate;
}
.immersive-background {
  position: fixed;
  inset: -30px;
  z-index: -2;
  filter: blur(54px);
  opacity: 0.36;
  overflow: hidden;
}
.immersive-background :deep(img) {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.immersive::before {
  content: '';
  position: fixed;
  inset: 0;
  z-index: -1;
  background: linear-gradient(180deg, #142e27aa, #112a23e8);
}
.immersive-content {
  min-height: 100%;
  width: min(650px, 100%);
  margin-inline: auto;
  padding: 14px 22px 10px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.immersive-content header {
  display: flex;
  align-items: center;
  gap: 14px;
  color: #e4f0e8;
}
.immersive button {
  border: 0;
  background: transparent;
  color: inherit;
}
.immersive button:hover {
  background: #ffffff19;
}
.immersive button:disabled {
  opacity: 0.55;
}
.immersive button:focus-visible,
.lyric-roll:focus-visible {
  outline: 2px solid #c6ead5;
  outline-offset: 2px;
}
.icon-control {
  display: inline-grid;
  place-items: center;
  min-width: 40px;
  min-height: 40px;
  border-radius: 50%;
}
.moving-track {
  display: grid;
  gap: 8px;
  transition-property: transform, opacity;
  transition-timing-function: ease-out;
}
.art-stage {
  display: grid;
  justify-items: center;
  min-width: 0;
}
.art-stage :deep(img),
.empty-cover {
  width: clamp(112px, 36vh, 300px);
  height: clamp(112px, 36vh, 300px);
  border-radius: 20px;
  box-shadow: 0 15px 42px #0918116b;
}
.art-stage :deep(img) {
  object-fit: cover;
  pointer-events: none;
}
.empty-cover {
  display: grid;
  place-items: center;
  background: #356650;
}
.swipe-area {
  touch-action: pan-x;
  user-select: none;
}
.lyric-preview {
  margin-top: 10px;
  height: 3.2em;
  max-width: min(520px, 96%);
  text-align: center;
  display: grid;
  align-content: start;
  gap: 4px;
}
.lyric-preview p {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin: 0;
  color: #f0faf4;
}
.lyric-preview p + p {
  opacity: 0.77;
}
.track-info {
  text-align: center;
  min-width: 0;
}
.track-info h2,
.track-info p {
  margin: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.track-info h2 {
  font-size: clamp(20px, 3vw, 30px);
}
.track-info p,
.track-info small {
  color: #deede3;
}
.track-info small {
  font-size: 12px;
}
.track-actions,
.immersive-controls {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: clamp(8px, 4vw, 38px);
}
.track-actions .text-control {
  min-width: 70px;
}
.text-control {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 10px;
  border-radius: 10px;
  font-size: 13px;
}
.immersive .favorite-selected {
  color: #f8d481;
}
.immersive .like-selected {
  color: #ffafc6;
}
.immersive-progress {
  display: flex;
  align-items: center;
  gap: 10px;
  font-variant-numeric: tabular-nums;
  font-size: 12px;
}
.immersive-progress input {
  flex: 1;
  min-width: 0;
  accent-color: #e0f3e7;
}
.immersive .primary-control {
  width: 58px;
  height: 58px;
  background: #f3fff8;
  color: #214c3c;
}
.immersive .primary-control:hover {
  background: #d8efe1;
}
.lyric-toggle span {
  border: 1px solid #d5e9dc;
  border-radius: 5px;
  padding: 1px 4px;
}
.immersive-status {
  min-height: 1.4em;
  margin: 0;
  color: #dcebe2;
  text-align: center;
  font-size: 13px;
}
.lyrics-pane {
  position: relative;
  height: calc(clamp(112px, 36vh, 300px) + 3.5em);
}
.lyric-roll {
  position: relative;
  box-sizing: border-box;
  height: 100%;
  overflow-y: auto;
  padding: 12px 15px 36px;
  scroll-behavior: smooth;
}
.lyric-roll p {
  margin: 10px 0;
  font-size: clamp(16px, 2.4vw, 22px);
  line-height: 1.45;
  color: #d0e3d7;
  text-align: center;
}
.lyric-roll p[aria-current='true'] {
  color: #fff;
  font-weight: 700;
}
.plain-lyrics {
  white-space: pre-wrap;
  line-height: 1.8;
  text-align: center;
}
.lyrics-state {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
}
.immersive .follow {
  position: absolute;
  bottom: 5px;
  right: 7px;
  background: #2d5e4b;
}
.queue-overlay {
  position: fixed;
  inset: 0;
  background: #14261ab8;
  display: flex;
  align-items: flex-end;
  justify-content: center;
}
.queue-panel {
  width: min(100%, 610px);
  max-height: 75vh;
  display: flex;
  flex-direction: column;
  border-radius: 20px 20px 0 0;
  background: #f6faf7;
  color: #243f34;
  padding: 16px;
}
.queue-panel header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.queue-panel h2 {
  margin: 0 8px;
}
.queue-panel small {
  font-size: 13px;
  color: #496257;
}
.queue-scroll {
  min-height: 0;
  overflow: auto;
}
.queue-entry {
  display: flex;
  align-items: center;
  gap: 4px;
}
.queue-row {
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  display: grid;
  align-items: center;
  text-align: left;
  gap: 12px;
  grid-template-columns: 40px minmax(0, 1fr) auto;
  padding: 8px;
  border-radius: 8px;
}
.queue-row :deep(img) {
  width: 40px;
  height: 40px;
  border-radius: 7px;
  object-fit: cover;
}
.queue-row strong,
.queue-row small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.queue-panel .queue-row:hover,
.queue-row[aria-current='true'] {
  background: #deebe2;
}
@media (max-height: 650px) {
  .immersive-content {
    gap: 6px;
    padding-top: 8px;
  }
  .art-stage :deep(img),
  .empty-cover {
    width: clamp(100px, 31vh, 190px);
    height: clamp(100px, 31vh, 190px);
  }
  .lyrics-pane {
    height: calc(clamp(100px, 31vh, 190px) + 3.5em);
  }
}
</style>
