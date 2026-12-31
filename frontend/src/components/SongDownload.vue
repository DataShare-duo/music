<script setup lang="ts">
import { Download, LoaderCircle } from 'lucide-vue-next'
import { downloadResource, useDownloads, type DownloadTrack } from '../stores/downloads'

defineProps<{ track: DownloadTrack; label?: boolean }>()
const downloads = useDownloads()
</script>

<template>
  <button
    type="button"
    class="song-download"
    :class="{ 'with-label': label }"
    :aria-label="'下载 ' + track.title"
    title="下载歌曲"
    :disabled="!!downloads.pending"
    @click.stop="downloads.start(track)"
    @dblclick.stop
  >
    <LoaderCircle v-if="downloads.pending === downloadResource(track)" class="spin" :size="17" />
    <Download v-else :size="17" aria-hidden="true" />
    <span v-if="label">下载</span>
  </button>
</template>

<style scoped>
.song-download {
  min-width: 34px;
  min-height: 36px;
  flex: 0 0 auto;
  border-radius: 8px;
  color: var(--green);
}
.song-download:hover {
  background: #e6efe8;
}
.song-download.with-label {
  gap: 6px;
  padding: 0 10px;
}
@media (pointer: coarse) {
  .song-download {
    min-width: 44px;
    min-height: 44px;
  }
}
</style>
