<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  LoaderCircle,
  Play,
  Pause,
  SkipBack,
  SkipForward,
  Volume2,
  Headphones,
  RotateCcw,
} from 'lucide-vue-next'
import { sourceNames, time } from '../api'
import { usePlayer } from '../stores/player'
import Cover from './Cover.vue'
import SongDownload from './SongDownload.vue'
const props = defineProps<{ desktop?: boolean; web?: boolean; downloadsEnabled?: boolean }>()
const emit = defineEmits<{ expand: []; share: [] }>()
const player = usePlayer(),
  element = ref<HTMLAudioElement>()
const song = computed(() => player.current ?? player.agentTrack)
const expandable = computed(() => props.desktop && !!player.current)
const sourceName = computed(() =>
  player.current
    ? player.session?.play_source_name || sourceNames[player.current.source]
    : player.agentTrack?.source_name,
)
onMounted(() => element.value && player.attach(element.value))
onUnmounted(() => player.detach())
</script>
<template>
  <footer class="player" aria-label="音乐播放器">
    <audio ref="element" preload="metadata" />
    <component
      :is="expandable ? 'button' : 'div'"
      v-if="song"
      class="now"
      :class="{ 'now-desktop': expandable }"
      :aria-label="expandable ? '展开播放器' : undefined"
      @click="expandable && emit('expand')"
    >
      <Cover
        :key="song.source + ':' + song.source_track_id"
        :url="player.current?.cover_url"
        :title="song.title"
      />
      <div class="now-text">
        <b>{{ song.title }}</b
        ><small>{{ song.artist }} · {{ sourceName }}</small>
      </div>
    </component>
    <div v-else class="now">
      <div class="placeholder"><Headphones :size="20" /></div>
      <div class="now-text"><b>让好音乐，陪你一会儿</b><small>选择一首歌曲，开始聆听</small></div>
    </div>
    <div class="controls">
      <div>
        <button aria-label="上一首" @click="player.next(-1)" :disabled="!player.current">
          <SkipBack :size="17" /></button
        ><button
          class="main-play"
          :aria-label="
            player.continuing
              ? '暂停自动续播'
              : player.playing
                ? '暂停'
                : player.failed
                  ? '重试播放'
                  : '播放'
          "
          @click="player.toggle()"
          :disabled="
            (!player.current &&
              player.agentTrack?.playback !== 'available' &&
              !player.resumeContinuation) ||
            (player.loading && !player.continuing)
          "
        >
          <Pause v-if="player.continuing" :size="18" fill="currentColor" /><LoaderCircle
            v-else-if="player.loading"
            class="spin"
            :size="19"
          /><RotateCcw v-else-if="player.failed" :size="18" /><Pause
            v-else-if="player.playing"
            :size="18"
            fill="currentColor"
          /><Play v-else :size="18" fill="currentColor" /></button
        ><button aria-label="下一首" @click="player.next(1)" :disabled="!player.current">
          <SkipForward :size="17" />
        </button>
        <SongDownload v-if="song && downloadsEnabled" :track="song" />
      </div>
      <label class="timeline"
        ><span>{{ time(player.position) }}</span
        ><input
          type="range"
          min="0"
          :max="player.duration || 1"
          :value="player.position"
          :disabled="!player.seekable"
          aria-label="播放进度"
          @change="player.seek(Number(($event.target as HTMLInputElement).value))"
        /><span>{{ time(player.duration) }}</span></label
      >
    </div>
    <label class="volume"
      ><Volume2 :size="17" /><input
        type="range"
        min="0"
        max="1"
        aria-label="音量"
        step=".01"
        :value="player.volume"
        @input="player.setVolume(Number(($event.target as HTMLInputElement).value))"
    /></label>
    <div v-if="player.message" class="player-message">
      <span role="status">{{ player.message }}</span>
      <button v-if="player.needsGesture" @click="player.toggle">继续播放</button>
      <button
        v-if="
          web &&
          player.failed &&
          player.current &&
          (player.current.id === 0 || player.hiddenIds.has(player.current.id))
        "
        class="desktop-share-action"
        @click="emit('share')"
      >
        获取桌面分享码
      </button>
    </div>
  </footer>
</template>
<style scoped>
.now-desktop {
  color: inherit;
  text-align: left;
  background: none;
  border: 0;
  padding: 0;
  border-radius: 8px;
  cursor: pointer;
}
.now-desktop:hover .now-text b {
  text-decoration: underline;
  text-underline-offset: 3px;
}
.desktop-share-action {
  min-height: 32px;
  margin-inline-start: 6px;
  padding: 0 8px;
  border-radius: 6px;
  background: #edf4ef;
  color: var(--green);
  font-weight: 600;
  white-space: nowrap;
}
</style>
