<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import {
  Activity,
  ChevronLeft,
  ChevronRight,
  CircleUserRound,
  Info,
  Play,
  Upload,
} from 'lucide-vue-next'
import { sourceNames, time } from '../api'
import { restoreSong, songKey } from '../desktop-songs'
import { browserSong } from '../browser-search'
import { type MarkKind, type SongEntry, usePersonal } from '../stores/personal'
import { usePlayer } from '../stores/player'
import Cover from './Cover.vue'
import SongDownload from './SongDownload.vue'

const props = defineProps<{ web?: boolean }>()
const emit = defineEmits<{ about: []; diagnostics: []; expand: [] }>()
const player = usePlayer()
const personal = usePersonal()
const tabs = [
  { kind: 'recent', label: '最近播放' },
  { kind: 'like', label: '喜欢' },
  { kind: 'favorite', label: '收藏' },
] as const
type Tab = 'recent' | MarkKind
const activeTab = ref<Tab>('recent')
const pages = reactive({ recent: 1, like: 1, favorite: 1 })
const avatarInput = ref<HTMLInputElement>()
const failedAvatar = ref(false)
const message = ref('')
const pendingKey = ref('')
const rowErrors = reactive<Record<string, string>>({})
let restoring: AbortController | null = null
const entries = computed(() => {
  const data = personal.profile
  if (!data) return []
  return activeTab.value === 'recent' ? data.recent.items : data[activeTab.value]
})
const totalPages = computed(() => Math.max(1, Math.ceil(entries.value.length / 20)))
const page = computed(() => Math.min(pages[activeTab.value], totalPages.value))
const rows = computed(() => entries.value.slice((page.value - 1) * 20, page.value * 20))

function cancelRestore() {
  restoring?.abort()
  restoring = null
  pendingKey.value = ''
  message.value = ''
}
watch(activeTab, cancelRestore)
watch(entries, (items) => {
  pages[activeTab.value] = page.value
  if (pendingKey.value && !items.some((entry) => entry.key === pendingKey.value)) cancelRestore()
})
watch(
  () => personal.avatar,
  () => (failedAvatar.value = false),
)
onUnmounted(cancelRestore)

function count(tab: Tab) {
  const data = personal.profile
  return (tab === 'recent' ? data?.recent.items.length : data?.[tab].length) || 0
}

function changePage(step: number) {
  cancelRestore()
  pages[activeTab.value] = Math.max(1, Math.min(totalPages.value, page.value + step))
}

function chooseAvatar(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void personal.enable(file)
}

async function play(item: SongEntry) {
  cancelRestore()
  const controller = new AbortController()
  restoring = controller
  pendingKey.value = item.key
  message.value = '正在重新验证歌曲…'
  try {
    if (player.current && songKey(player.current) === item.key && player.session && !player.failed)
      await player.toggle()
    else {
      const song =
        props.web && item.song.duration > 0
          ? browserSong(item.song)
          : await restoreSong(item.song, controller.signal, (status) => (message.value = status))
      controller.signal.throwIfAborted()
      delete rowErrors[item.key]
      await player.play(song, [song])
    }
    if (!controller.signal.aborted) {
      message.value = ''
      emit('expand')
    }
  } catch (error) {
    if (!controller.signal.aborted) {
      rowErrors[item.key] = '暂不可播放，记录已保留'
      message.value = (error as Error).message
    }
  } finally {
    if (restoring === controller) {
      restoring = null
      pendingKey.value = ''
    }
  }
}

function remove(item: SongEntry) {
  if (activeTab.value === 'recent') void personal.removeHistory('recent', item.key)
  else void personal.mark(activeTab.value, item.song, false)
}

function clearRecent() {
  if (window.confirm('确定清空最近播放记录？')) void personal.clearHistory('recent')
}
</script>

<template>
  <section class="library-view" aria-label="个人空间">
    <header class="profile">
      <button
        class="profile-avatar"
        aria-label="选择个人头像"
        :disabled="personal.busy"
        @click="avatarInput?.click()"
      >
        <img
          v-if="personal.avatar && !failedAvatar"
          :src="personal.avatar"
          alt="个人头像"
          @error="failedAvatar = true"
        />
        <CircleUserRound v-else :size="38" :stroke-width="1.4" />
      </button>
      <div>
        <h1>我的音乐空间</h1>
        <p>
          {{
            personal.active ? '播放记录、喜欢和收藏保存在本机' : '启用后保存播放记录、喜欢和收藏'
          }}
        </p>
      </div>
      <input
        ref="avatarInput"
        type="file"
        hidden
        accept="image/jpeg,image/png,image/webp"
        @change="chooseAvatar"
      />
      <button
        v-if="personal.active"
        class="outline profile-control"
        :disabled="personal.busy"
        @click="avatarInput?.click()"
      >
        <Upload :size="16" />{{ personal.avatar ? '更换头像' : '选择头像' }}
      </button>
    </header>

    <div v-if="!personal.active" class="library-actions">
      <button class="primary" :disabled="personal.busy" @click="avatarInput?.click()">
        选择头像并启用
      </button>
      <button class="outline" :disabled="personal.busy" @click="personal.enable()">
        暂不设头像，直接启用
      </button>
    </div>
    <div v-if="personal.error" class="notice error" role="alert">
      {{ personal.error }}<button @click="personal.load()">重试同步</button>
    </div>

    <template v-if="personal.active">
      <div class="library-tabs" role="tablist" aria-label="个人曲库">
        <button
          v-for="tab in tabs"
          :key="tab.kind"
          :id="'library-' + tab.kind"
          :class="{ selected: activeTab === tab.kind }"
          role="tab"
          :aria-selected="activeTab === tab.kind"
          aria-controls="desktop-library-panel"
          @click="activeTab = tab.kind"
        >
          {{ tab.label }} <span>{{ count(tab.kind) }}</span>
        </button>
      </div>
      <div
        id="desktop-library-panel"
        class="library-panel"
        role="tabpanel"
        :aria-labelledby="'library-' + activeTab"
      >
        <div class="library-heading">
          <h2>
            {{ tabs.find((item) => item.kind === activeTab)?.label }}
            <small>{{ entries.length }} 首</small>
          </h2>
          <button
            v-if="activeTab === 'recent' && entries.length"
            class="outline"
            @click="clearRecent"
          >
            清空记录
          </button>
        </div>
        <p v-if="message" class="notice" role="status">{{ message }}</p>
        <p v-if="!rows.length" class="library-empty">
          暂无{{ tabs.find((item) => item.kind === activeTab)?.label }}歌曲
        </p>
        <ul v-else class="personal-rows">
          <li v-for="item in rows" :key="item.key">
            <button
              class="library-track"
              :aria-label="'播放 ' + item.song.title"
              :disabled="pendingKey === item.key"
              @click="play(item)"
            >
              <Cover :url="item.song.cover_url" :title="item.song.title" />
              <span>
                <strong>{{ item.song.title }}</strong>
                <small
                  >{{ item.song.artist }} ·
                  {{ item.sourceName || sourceNames[item.song.source] }}</small
                >
                <small v-if="rowErrors[item.key]" class="row-error">{{
                  rowErrors[item.key]
                }}</small>
              </span>
              <time v-if="activeTab === 'recent'">{{ new Date(item.at).toLocaleString() }}</time>
              <span v-else>{{ time(item.song.duration) }}</span
              ><Play :size="16" />
            </button>
            <SongDownload :track="item.song" />
            <button
              class="library-remove"
              :aria-label="(activeTab === 'recent' ? '删除记录 ' : '取消标记 ') + item.song.title"
              @click="remove(item)"
            >
              {{ activeTab === 'recent' ? '删除' : '取消' }}
            </button>
          </li>
        </ul>
        <div v-if="totalPages > 1" class="pages">
          <button class="outline" :disabled="page <= 1" @click="changePage(-1)">
            <ChevronLeft :size="16" />上一页
          </button>
          <span>{{ page }} / {{ totalPages }}</span>
          <button class="outline" :disabled="page >= totalPages" @click="changePage(1)">
            下一页<ChevronRight :size="16" />
          </button>
        </div>
      </div>
    </template>

    <div class="library-tools">
      <button class="outline" @click="emit('about')"><Info :size="16" />关于听见</button>
      <button class="outline" @click="emit('diagnostics')">
        <Activity :size="16" />服务检查与播放事件
      </button>
    </div>
  </section>
</template>

<style scoped>
.library-view {
  display: grid;
  gap: 22px;
}
.profile {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 18px;
  padding: 26px;
  background: #e8f0e9;
  border-radius: 18px;
}
.profile h1,
.profile p,
.library-heading h2 {
  margin: 0;
}
.profile h1 {
  font-size: clamp(22px, 4vw, 32px);
}
.profile p,
.library-heading small {
  color: #52685e;
}
.profile p {
  margin-top: 8px;
}
.profile-avatar {
  width: 70px;
  height: 70px;
  display: grid;
  place-items: center;
  border-radius: 50%;
  border: 1px solid #bccfc3;
  color: #28624e;
  background: #fff;
  overflow: hidden;
  flex: none;
}
.profile-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.profile-control {
  margin-left: auto;
}
.library-actions,
.library-tools {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}
.library-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  border-bottom: 1px solid #dce6e0;
}
.library-tabs button {
  background: none;
  border: 0;
  border-bottom: 3px solid transparent;
  padding: 10px 16px;
  color: #51665e;
}
.library-tabs button.selected {
  border-bottom-color: #28624e;
  color: #214f40;
  font-weight: 700;
}
.library-tabs span {
  margin-left: 4px;
  font-size: 0.85em;
}
.library-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}
.library-heading h2 {
  font-size: 20px;
}
.library-heading small {
  font-weight: 400;
  margin-left: 6px;
}
.library-empty {
  color: #566c62;
  padding: 26px 0;
}
.personal-rows {
  padding: 0;
  margin: 0;
  list-style: none;
}
.personal-rows li {
  display: flex;
  gap: 8px;
  align-items: center;
  border-bottom: 1px solid #e2eae6;
}
.library-track {
  flex: 1;
  min-width: 0;
  display: grid;
  grid-template-columns: 44px minmax(90px, 1fr) minmax(30px, auto) 16px;
  text-align: left;
  gap: 12px;
  align-items: center;
  padding: 10px 7px;
  color: inherit;
  border: 0;
  background: none;
  border-radius: 8px;
}
.library-track:hover {
  background: #e8f0e9;
}
.library-track :deep(img) {
  width: 44px;
  height: 44px;
  border-radius: 7px;
  object-fit: cover;
}
.library-track strong,
.library-track small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.library-track small,
.library-track time,
.library-track > span:last-of-type {
  font-size: 12px;
  color: #536961;
}
.library-track .row-error,
.library-remove {
  color: #a0413f;
}
.library-remove {
  padding: 9px;
  background: none;
  border: 0;
}
@media (max-width: 700px) {
  .library-track {
    grid-template-columns: 38px minmax(80px, 1fr) 16px;
    gap: 8px;
  }
  .library-track :deep(img) {
    width: 38px;
    height: 38px;
  }
  .library-track time,
  .library-track > span:nth-last-child(2) {
    display: none;
  }
}
</style>
