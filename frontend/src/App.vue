<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  Search,
  Compass,
  ArrowUpRight,
  Play,
  Pause,
  Music2,
  LoaderCircle,
  ChevronLeft,
  ChevronRight,
  AlertCircle,
  X,
  Waves,
  Check,
  Link2,
  Download,
  Bot,
  UserRound,
} from 'lucide-vue-next'
import {
  api,
  ApiError,
  appSources,
  sourceNames,
  time,
  type ProviderSource,
  type Song,
  type SongList,
  type Source,
} from './api'
import { searchFromBrowser, supplementSearch } from './browser-search'
import { sameSong, songKey } from './desktop-songs'
import { usePlayer } from './stores/player'
import { logoutStorageKey, usePersonal } from './stores/personal'
import Cover from './components/Cover.vue'
import ClientDownloads from './components/ClientDownloads.vue'
import DownloadShelf from './components/DownloadShelf.vue'
import SongDownload from './components/SongDownload.vue'
import AgentConnect from './components/AgentConnect.vue'
import CloudAccount from './components/CloudAccount.vue'
import PlayerBar from './components/PlayerBar.vue'
import DesktopDiagnostics from './components/DesktopDiagnostics.vue'
import DesktopLibrary from './components/DesktopLibrary.vue'
import DesktopPlayer from './components/DesktopPlayer.vue'
import DesktopShare from './components/DesktopShare.vue'
import { useDesktopMediaSession } from './media-session'
import { useDownloads } from './stores/downloads'

const props = defineProps<{ desktop?: boolean; cloud?: boolean; local?: boolean }>()
const publicWeb = props.cloud && !props.local
const showDownloads = props.cloud
const downloadsPath = '/downloads'
const agentPath = '/agent'
type LinkPage = 'downloads' | 'agent'
function linkedPage(): LinkPage | undefined {
  const path = location.pathname.replace(/\/$/, '')
  if (publicWeb && path === agentPath) return 'agent'
  if (showDownloads && path === downloadsPath) return 'downloads'
}
const personal = usePersonal()
const downloads = useDownloads()
downloads.local = !!props.local
if (props.cloud) personal.configureCloud(props.local)
const player = usePlayer(),
  mode = ref<'home' | 'search' | 'mine' | 'diagnostics' | LinkPage>(linkedPage() || 'home'),
  query = ref(''),
  searched = ref(''),
  source = ref<Source>('kuwo'),
  sources = ref<ProviderSource[]>([]),
  result = ref<SongList | null>(null),
  loading = ref(false),
  error = ref(''),
  searchRetryMessage = ref(''),
  page = ref(1),
  aboutOpen = ref(false),
  playerOpen = ref(false),
  sharing = ref<{ song: Song | null }>(),
  items = computed(() =>
    (result.value?.items || []).filter(
      (song) => mode.value === 'search' || !player.hiddenIds.has(song.id),
    ),
  ),
  featured = computed(() => items.value.slice(0, 4)),
  isCurrent = (s: Song) => sameSong(s, player.current)
if (props.desktop) {
  player.enableDesktop(publicWeb)
  useDesktopMediaSession(player)
  watch(
    () => player.started,
    (started) => {
      if (started) void personal.recordRecent(started.song, started.sourceName, started.at)
    },
  )
}
const browsing = computed(() => mode.value === 'home' || mode.value === 'search')
const showLinkedTrack = ref(false)
const linkedTrack = computed(() => (showLinkedTrack.value ? player.agentTrack : null))
const linkedPlayLabel = computed(() => {
  if (player.loading) return '正在加载'
  if (player.playing) return '暂停播放'
  if (player.failed) return '重试播放'
  const paused = player.position > 0 && player.position < player.duration
  return player.needsGesture || paused ? '继续播放' : '播放歌曲'
})
const searchHint = props.desktop ? '聚合搜索各音乐来源' : '选择音乐来源，找到你想听的版本'
const searchBackoff = computed(
  () => mode.value === 'search' && !!searched.value && searchRetryMessage.value,
)
const rowOffset = computed(() => (page.value - 1) * (publicWeb ? 12 : 20))
const searchEmpty = computed(() => {
  const data = result.value
  if (mode.value !== 'search' || !data || data.refreshing || items.value.length) return
  if (data.search_sources?.length && data.search_sources.every((item) => item.status === 'error'))
    return { title: '音乐来源暂未返回结果', detail: '请稍后重试' }
  return { title: '未找到匹配的歌曲', detail: '可以试试完整歌名，或在歌名后加上歌手名' }
})
const searchInput = ref<HTMLInputElement>()
function focusSearch() {
  searchInput.value?.focus()
}
function openSearch() {
  if (mode.value !== 'search') {
    ++version
    clearTimeout(timer)
    controller?.abort()
    mode.value = 'search'
    searched.value = ''
    page.value = 1
    result.value = null
    error.value = ''
    loading.value = false
  }
  window.scrollTo({ top: 0, behavior: 'smooth' })
  void nextTick(() => focusSearch())
}

const moods = ['华语流行', '抖音热歌', '民谣', '治愈', '轻音乐', '经典华语']
let timer: ReturnType<typeof setTimeout> | undefined,
  controller: AbortController | undefined,
  version = 0,
  searchRetryAt = 0
function cancelLoad() {
  ++version
  clearTimeout(timer)
  controller?.abort()
  loading.value = false
}

function openAuxiliary(target: 'mine' | 'diagnostics' | LinkPage) {
  if (mode.value === target && (target === 'downloads' || target === 'agent')) return
  cancelLoad()
  playerOpen.value = false
  aboutOpen.value = false
  mode.value = target
  if (target === 'mine' && props.cloud) void personal.load()
  window.scrollTo({ top: 0 })
}

function openLinkPage(event: MouseEvent, target: LinkPage) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
  event.preventDefault()
  openAuxiliary(target)
}

function syncLinkPage() {
  const target = linkedPage()
  if (target) openAuxiliary(target)
  else if (mode.value === 'downloads' || mode.value === 'agent') home()
}

if (showDownloads) {
  watch(mode, (next) => {
    const fragment = props.local ? location.hash : ''
    const current = linkedPage()
    if (next === 'downloads' || next === 'agent') {
      if (current !== next)
        history.pushState(null, '', (next === 'agent' ? agentPath : downloadsPath) + fragment)
    } else if (current) {
      history.pushState(null, '', '/' + fragment)
    }
  })
}

function clearSearchHistory() {
  if (window.confirm('确定清空搜索历史？')) void personal.clearHistory('search')
}

function openSharedPlayer() {
  sharing.value = undefined
  playerOpen.value = true
}

let directPage: SongList | undefined
async function loadWebSearch(signal: AbortSignal) {
  const keyword = searched.value
  if (!directPage) {
    const local = await searchFromBrowser(keyword, page.value, signal, (partial) => {
      if (!signal.aborted) result.value = partial
    })
    signal.throwIfAborted()
    directPage = local
    result.value = { ...local, refreshing: true }
  }
  if (searchRetryAt > Date.now()) return directPage
  return supplementSearch(directPage, keyword, signal)
}

async function load(poll = false) {
  if (!poll) directPage = undefined
  if (!browsing.value || (props.desktop && document.hidden)) return
  if (mode.value === 'search' && !searched.value.trim()) return
  const searchPage = mode.value === 'search'
  const webSearch = publicWeb && searchPage
  const waitingForCloud = result.value?.refreshing || searchBackoff.value
  if (webSearch && poll && (loading.value || (result.value && !waitingForCloud))) return
  clearTimeout(timer)
  if (searchPage && searchRetryAt <= Date.now()) searchRetryMessage.value = ''
  const token = ++version
  const availabilityRevision = player.availabilityRevision
  controller?.abort()
  controller = new AbortController()
  if (!poll) loading.value = true
  error.value = ''
  const path =
    mode.value === 'home'
      ? poll && result.value?.items.length
        ? `/home?ids=${result.value.items.map((song) => song.id).join(',')}`
        : '/home'
      : `/search?q=${encodeURIComponent(searched.value)}${props.desktop ? '' : '&source=' + source.value}&page=${page.value}`
  try {
    const data = webSearch
      ? await loadWebSearch(controller.signal)
      : await api<SongList>(path, { signal: controller.signal })
    if (token !== version) return
    if (!searchPage) {
      player.restoreVerified(data.items, availabilityRevision)
      player.rememberRecommendations(data.items)
    }
    result.value = data
  } catch (e) {
    if (token !== version || (e as Error).name === 'AbortError') return
    if (webSearch && directPage) result.value = directPage
    if (
      publicWeb &&
      searchPage &&
      e instanceof ApiError &&
      (e.code === 'service_busy' || e.code === 'rate_limited')
    ) {
      const limited = e.code === 'rate_limited'
      searchRetryAt = Date.now() + (e.retryAfter ?? (limited ? 60 : 5)) * 1000
      searchRetryMessage.value = limited
        ? '搜索请求过于频繁，稍后自动重试'
        : '搜索服务繁忙，稍后自动重试'
    } else {
      error.value = (e as Error).message
    }
  } finally {
    if (token === version) {
      loading.value = false
      const needsRefresh = !webSearch || result.value?.refreshing || searchBackoff.value
      if (needsRefresh && (!props.desktop || !document.hidden)) {
        const delay = searchBackoff.value
          ? Math.max(0, searchRetryAt - Date.now())
          : result.value?.refreshing
            ? 3000
            : 60000
        timer = setTimeout(() => void load(true), delay)
      }
    }
  }
}
function search(q = query.value) {
  if (!q.trim()) return
  query.value = searched.value = q.trim()
  mode.value = 'search'
  page.value = 1
  result.value = null
  if (props.desktop) void personal.recordSearch(searched.value)
  void load()
}
function home() {
  showLinkedTrack.value = false
  if (player.agentTrack && player.agentTrack.playback !== 'available') player.agentTrack = null
  if (publicWeb && location.pathname === '/' && location.search) {
    const url = new URL(location.href)
    if (url.searchParams.get('view') === '1' || url.searchParams.get('play') === '1') {
      for (const key of ['view', 'play', 's', 't']) url.searchParams.delete(key)
      history.replaceState(history.state, '', url)
    }
  }
  mode.value = 'home'
  query.value = ''
  searched.value = ''
  page.value = 1
  result.value = null
  void load()
}
function selectSource(value: Source) {
  source.value = value
  changeSource()
}
function changeSource() {
  if (mode.value === 'search' && searched.value.trim()) {
    page.value = 1
    result.value = null
    void load()
  }
}
function turnPage(d: number) {
  page.value += d
  result.value = null
  void load()
  scrollTo({ top: 0, behavior: 'smooth' })
}
function play(s: Song) {
  if (isCurrent(s) && player.session && !player.failed) void player.toggle()
  else void player.play(s, items.value)
}
function songSource(song: Song) {
  if (isCurrent(song) && player.session?.play_source_name) return player.session.play_source_name
  return (
    song.play_source_name ||
    (song.play_source
      ? sourceNames[song.play_source]
      : mode.value === 'search'
        ? sourceNames[song.source]
        : '待确认')
  )
}
function shuffle() {
  const s = items.value[Math.floor(Math.random() * items.value.length)]
  if (s) void player.play(s, items.value)
}
const refreshWhenVisible = () => {
  if (!document.hidden) {
    void load(true)
    if (props.cloud && (personal.accountStatus === 'unavailable' || personal.logoutPending))
      void personal.load()
  } else if (props.desktop) cancelLoad()
}
const refreshAccount = () => {
  if (props.cloud) void personal.load()
}
const syncAccount = (event: StorageEvent) => {
  if (event.key === logoutStorageKey) personal.syncLogout(event.newValue === '1')
}
onMounted(() => {
  if (showDownloads) window.addEventListener('popstate', syncLinkPage)
  window.addEventListener('focus', refreshWhenVisible)
  document.addEventListener('visibilitychange', refreshWhenVisible)
  window.addEventListener('online', refreshAccount)
  window.addEventListener('pageshow', refreshAccount)
  window.addEventListener('storage', syncAccount)
  if (publicWeb && location.pathname === '/') {
    const params = new URLSearchParams(location.search)
    const source = params.get('s')
    const trackId = params.get('t')
    const playNow = params.get('play') === '1'
    if (source && trackId && (playNow || params.get('view') === '1')) {
      showLinkedTrack.value = true
      void player.openAgentTrack(source, trackId, playNow)
    }
  }
  void load()
  if (props.desktop) void personal.load()
  else
    void api<ProviderSource[]>('/sources')
      .then((v) => (sources.value = v))
      .catch(() => {})
})
onUnmounted(() => {
  ++version
  if (showDownloads) window.removeEventListener('popstate', syncLinkPage)
  window.removeEventListener('focus', refreshWhenVisible)
  document.removeEventListener('visibilitychange', refreshWhenVisible)
  window.removeEventListener('online', refreshAccount)
  window.removeEventListener('pageshow', refreshAccount)
  window.removeEventListener('storage', syncAccount)
  clearTimeout(timer)
  controller?.abort()
})
</script>
<template>
  <div class="app">
    <aside class="side">
      <a class="brand" href="/" @click.prevent="home"
        ><span><Waves :size="25" /></span><b>听见<small>LISTEN & FEEL</small></b></a
      ><label>你的音乐空间</label
      ><button :class="{ active: mode === 'home' }" @click="home">
        <Compass :size="19" />发现音乐</button
      ><button :class="{ active: mode === 'search' }" @click="openSearch">
        <Search :size="19" />搜索歌曲
      </button>
      <button v-if="desktop" @click="sharing = { song: null }"><Link2 :size="19" />打开分享</button>
      <a
        v-if="showDownloads"
        class="downloads-nav"
        :class="{ active: mode === 'downloads' }"
        :href="downloadsPath"
        :aria-current="mode === 'downloads' ? 'page' : undefined"
        title="客户端下载"
        @click="openLinkPage($event, 'downloads')"
      >
        <Download :size="19" aria-hidden="true" />客户端下载
      </a>
      <a
        v-if="publicWeb"
        class="downloads-nav"
        :class="{ active: mode === 'agent' }"
        :href="agentPath"
        :aria-current="mode === 'agent' ? 'page' : undefined"
        @click="openLinkPage($event, 'agent')"
      >
        <Bot :size="19" aria-hidden="true" />Agent 接入
      </a>
      <div class="side-note">
        <Music2 :size="29" /><b>音乐，不止一种心情</b>
        <p>在熟悉的旋律里<br />找到属于自己的片刻</p>
        <small>JUST PRESS PLAY</small>
      </div>
      <button
        class="side-foot"
        :class="{ active: mode === 'mine' }"
        @click="desktop ? openAuxiliary('mine') : (aboutOpen = true)"
      >
        <img v-if="desktop && personal.avatar" class="side-avatar" :src="personal.avatar" alt="" />
        <i v-else />{{ desktop ? '我的音乐空间' : '个人音乐空间' }}<ArrowUpRight :size="14" />
      </button>
    </aside>
    <div class="workspace">
      <main>
        <nav class="mobile-nav" aria-label="页面导航">
          <button :class="{ active: mode === 'home' }" @click="home">
            <Compass :size="17" />发现音乐
          </button>
          <button :class="{ active: mode === 'search' }" @click="openSearch">
            <Search :size="17" />搜索歌曲
          </button>
          <button
            v-if="desktop"
            :class="{ active: mode === 'mine' }"
            @click="openAuxiliary('mine')"
          >
            <UserRound :size="17" />我的
          </button>
          <button v-if="desktop" @click="sharing = { song: null }">
            <Link2 :size="17" />打开分享
          </button>
          <a
            v-if="publicWeb"
            class="downloads-nav"
            :class="{ active: mode === 'agent' }"
            :href="agentPath"
            :aria-current="mode === 'agent' ? 'page' : undefined"
            @click="openLinkPage($event, 'agent')"
          >
            <Bot :size="17" aria-hidden="true" />Agent 接入
          </a>
          <a
            v-if="showDownloads"
            class="downloads-nav"
            :class="{ active: mode === 'downloads' }"
            :href="downloadsPath"
            :aria-current="mode === 'downloads' ? 'page' : undefined"
            @click="openLinkPage($event, 'downloads')"
          >
            <Download :size="17" aria-hidden="true" />客户端下载
          </a>
        </nav>
        <ClientDownloads v-if="mode === 'downloads'" :mobile-only="local" />
        <AgentConnect v-if="mode === 'agent'" />
        <CloudAccount v-if="cloud && mode === 'mine'" :import-legacy="local" />
        <DesktopLibrary
          v-if="mode === 'mine' && (!cloud || personal.active)"
          :web="publicWeb"
          @expand="playerOpen = true"
          @about="aboutOpen = true"
          @diagnostics="openAuxiliary('diagnostics')"
        />
        <DesktopDiagnostics v-if="mode === 'diagnostics'" @back="openAuxiliary('mine')" />
        <section v-if="mode === 'home'" class="hero">
          <div v-if="linkedTrack" class="catalog-detail">
            <small>{{ linkedTrack.source_name }} · {{ time(linkedTrack.duration) }}</small>
            <h1>{{ linkedTrack.title }}</h1>
            <p>{{ [linkedTrack.artist, linkedTrack.album].filter(Boolean).join(' · ') }}</p>
            <div v-if="linkedTrack.playback === 'available'" class="row-actions">
              <button class="primary" :disabled="player.loading" @click="player.toggle()">
                <LoaderCircle v-if="player.loading" class="spin" :size="16" />
                <Pause v-else-if="player.playing" :size="16" fill="currentColor" />
                <Play v-else :size="16" fill="currentColor" />
                {{ linkedPlayLabel }}
              </button>
              <SongDownload :track="linkedTrack" label />
            </div>
            <template v-else>
              <p>这首歌目前只有曲目信息，暂无可播放的录音</p>
              <button class="outline" @click="home">返回发现</button>
            </template>
          </div>
          <div v-else>
            <small>● EVERYDAY, A NEW SOUND</small>
            <h1>把生活，<br />调到喜欢的频率<span>。</span></h1>
            <p>
              不必急着出发，先让一首歌陪着你<br />{{
                desktop ? '从多种音源出发，遇见今天的好心情' : '从汽水音乐出发，遇见今天的好心情'
              }}
            </p>
            <button class="primary" :disabled="!items.length" @click="shuffle">
              <Play :size="15" fill="currentColor" />随心听一首<ArrowUpRight :size="15" />
            </button>
          </div>
          <div class="record">
            <div><Waves :size="28" /><b>听 见</b><small>33⅓ RPM · SIDE A</small></div>
          </div>
        </section>
        <button
          v-if="desktop && mode === 'home'"
          class="outline desktop-search-entry"
          @click="openSearch"
        >
          <Search :size="17" />按歌名或歌手搜索
        </button>
        <div v-if="mode === 'home'" class="heading">
          <div>
            <small>PICK YOUR MOOD</small>
            <h2>此刻，想听什么<span>?</span></h2>
          </div>
          <em>给日常加一点旋律</em>
        </div>
        <div v-if="mode === 'home'" class="moods">
          <button v-for="m in moods" :key="m" @click="search(m)">
            {{ m }} <ArrowUpRight :size="13" />
          </button>
        </div>
        <section v-if="featured.length && mode === 'home'" class="featured">
          <div v-for="(song, i) in featured" :key="song.id" class="featured-card">
            <button class="featured-play" @click="play(song)">
              <div>
                <Cover :url="song.cover_url" :title="song.title" /><span>0{{ i + 1 }}</span
                ><i
                  ><Pause
                    v-if="isCurrent(song) && player.playing"
                    :size="16"
                    fill="currentColor" /><Play v-else :size="16" fill="currentColor"
                /></i>
              </div>
              <b>{{ song.title }}</b
              ><small>{{ song.artist }}</small>
            </button>
            <SongDownload v-if="cloud" :track="song" />
          </div>
        </section>
        <DownloadShelf v-if="local && mode === 'home'" />
        <section v-if="browsing" class="songs">
          <div class="heading">
            <div>
              <small>{{
                mode === 'home' ? 'FRESH FINDS, JUST FOR YOU' : 'FIND YOUR NEXT FAVORITE'
              }}</small>
              <h2>
                {{
                  mode === 'home'
                    ? '发现好音乐'
                    : searched
                      ? `“${searched}” 的搜索结果`
                      : '搜索歌曲'
                }}
                <sup v-if="mode === 'home' || searched">{{ items.length }} 首</sup>
              </h2>
              <p>
                {{ mode === 'home' ? '热门关键词推荐 · 仅展示已验证完整版' : searchHint }}
              </p>
            </div>
            <button v-if="mode === 'home'" class="outline" :disabled="loading" @click="load()">
              换一批
            </button>
          </div>
          <form v-if="mode === 'search'" class="search-page-form" @submit.prevent="search()">
            <Search :size="18" />
            <input
              ref="searchInput"
              v-model="query"
              aria-label="搜索歌曲或歌手"
              placeholder="搜索歌曲、歌手"
              maxlength="100"
            />
            <button type="submit" :disabled="!query.trim()">搜索</button>
          </form>
          <div v-if="mode === 'search' && !desktop" class="toolbar">
            <div class="sources" aria-label="搜索音乐来源">
              <button
                v-for="key in appSources"
                :key="key"
                :class="{ selected: source === key }"
                :disabled="sources.find((item) => item.id === key)?.enabled === false"
                @click="selectSource(key)"
              >
                {{ sourceNames[key] }}
              </button>
            </div>
          </div>
          <section v-if="desktop && mode === 'search' && !searched" class="desktop-search-hints">
            <div v-if="personal.profile?.search.items.length">
              <div class="search-history-header">
                <h3>搜索历史</h3>
                <button class="outline" @click="clearSearchHistory">清空历史</button>
              </div>
              <div class="history-items">
                <div
                  v-for="entry in personal.profile.search.items"
                  :key="entry.key"
                  class="history-item"
                >
                  <button @click="search(entry.query)">{{ entry.query }}</button>
                  <button
                    :aria-label="'删除搜索 ' + entry.query"
                    @click="personal.removeHistory('search', entry.key)"
                  >
                    <X :size="14" />
                  </button>
                </div>
              </div>
            </div>
            <h3>从这里开始听</h3>
            <div class="moods">
              <button v-for="m in moods" :key="m" @click="search(m)">
                {{ m }}<ArrowUpRight :size="13" />
              </button>
            </div>
          </section>
          <p
            v-if="desktop && mode === 'search' && personal.error"
            class="notice error"
            role="alert"
          >
            {{ personal.error }}
          </p>
          <div
            v-if="
              desktop &&
              mode === 'search' &&
              !result?.refreshing &&
              result?.search_sources?.some((item) => item.status === 'error')
            "
            class="source-errors"
            role="status"
          >
            <span
              v-for="item in result.search_sources.filter((row) => row.status === 'error')"
              :key="item.source"
            >
              {{ sourceNames[item.source] }}{{ item.stale ? '暂时使用缓存' : '暂时未返回结果' }}
            </span>
          </div>
          <div v-if="searchBackoff" class="notice" role="status">
            <LoaderCircle class="spin" :size="15" />{{ searchBackoff }}
          </div>
          <div v-else-if="error" class="notice error" role="alert">
            <AlertCircle :size="16" />{{ error }}<button @click="() => load()">重试</button>
          </div>
          <div v-else-if="!searchEmpty && (result?.message || result?.refreshing)" class="notice">
            <LoaderCircle v-if="result?.refreshing" class="spin" :size="15" /><AlertCircle
              v-else
              :size="15"
            />{{
              result?.message || (mode === 'search' ? '正在搜索歌曲' : '正在后台验证可播放歌曲')
            }}
            <span v-if="mode === 'home' && result?.verification_total" class="verification-progress"
              >已验证 {{ result.verification_available || 0 }} /
              {{ result.verification_total }} 首，待验证
              {{ result.verification_pending || 0 }} 首</span
            >
          </div>
          <div v-if="loading && !items.length" class="empty">
            <LoaderCircle class="spin" :size="27" />
            <p>正在寻找好音乐…</p>
          </div>
          <div v-else-if="items.length" class="table" role="table" aria-label="歌曲列表">
            <div class="tr th" role="row">
              <span>#</span><span>歌曲 / 歌手</span><span>专辑</span><span>歌曲来源</span
              ><span>全曲时长</span><span />
            </div>
            <div
              v-for="(song, i) in items"
              :key="song.id || songKey(song)"
              class="tr"
              role="row"
              :class="{ current: isCurrent(song) }"
              @dblclick="play(song)"
            >
              <span>{{ String(rowOffset + i + 1).padStart(2, '0') }}</span
              ><button class="song" @click="play(song)">
                <Cover :url="song.cover_url" :title="song.title" /><span
                  ><b>{{ song.title }}</b
                  ><small>{{ song.artist }}</small></span
                ></button
              ><span class="album">{{ song.album || '—' }}</span
              ><span class="source-col">{{ songSource(song) }}</span
              ><span>{{ song.duration ? time(song.duration) : '—' }}</span>
              <div class="row-actions">
                <button
                  class="row-play"
                  :aria-label="`${isCurrent(song) && player.playing ? '暂停' : '播放'} ${song.title}`"
                  @click="play(song)"
                >
                  <LoaderCircle
                    v-if="isCurrent(song) && player.loading"
                    class="spin"
                    :size="15"
                  /><Pause
                    v-else-if="isCurrent(song) && player.playing"
                    :size="15"
                    fill="currentColor"
                  /><Play v-else :size="15" fill="currentColor" /></button
                ><SongDownload v-if="cloud" :track="song" />
              </div>
            </div>
          </div>
          <div
            v-else-if="
              !loading &&
              !searchBackoff &&
              !(publicWeb && mode === 'search' && error) &&
              !(desktop && mode === 'search' && !searched)
            "
            class="empty"
          >
            <div>
              <Search v-if="mode === 'search' && !searched" :size="28" /><Music2
                v-else
                :size="28"
              />
            </div>
            <h3>
              {{
                searchEmpty?.title ??
                (mode === 'search' && !searched
                  ? '输入关键词开始搜索'
                  : result?.refreshing
                    ? mode === 'search'
                      ? '正在搜索歌曲'
                      : '好音乐正在路上'
                    : '暂未找到可确认完整版的歌曲')
              }}
            </h3>
            <p>
              {{
                searchEmpty?.detail ??
                (mode === 'search' && !searched
                  ? '输入歌曲名或歌手，点击“搜索”或按 Enter 开始搜索'
                  : result?.refreshing
                    ? mode === 'search'
                      ? '各来源的结果会陆续显示'
                      : '首次验证需要一点时间，页面会自动更新'
                    : '系统会定期重新检查可播放歌曲')
              }}
            </p>
          </div>
          <div v-if="mode === 'search' && (page > 1 || result?.has_more)" class="pages">
            <button class="outline" :disabled="page === 1" @click="turnPage(-1)">
              <ChevronLeft :size="15" />上一页</button
            ><span>第 {{ page }} 页</span
            ><button
              class="outline"
              :disabled="!result?.has_more || page >= 100"
              @click="turnPage(1)"
            >
              下一页<ChevronRight :size="15" />
            </button>
          </div>
          <div class="foot">
            <span><Check :size="12" />仅在播放时实时获取音频链接</span
            ><span v-if="mode === 'home'">列表时长为歌曲总时长，播放时使用已验证完整版</span>
          </div>
        </section>
        <div class="page-foot">
          听见 LISTEN & FEEL
          <span>作者：DataShare · 给生活留一点音乐的时间 · 仅供个人非商业使用</span>
        </div>
      </main>
    </div>
    <PlayerBar
      v-show="!playerOpen"
      :desktop="desktop"
      :web="publicWeb"
      :downloads-enabled="cloud"
      @expand="playerOpen = true"
      @share="sharing = { song: player.current }"
    />
    <DesktopPlayer
      v-if="desktop && playerOpen"
      @close="playerOpen = false"
      @personal="openAuxiliary('mine')"
      @share="sharing = { song: player.current }"
    />
    <DesktopShare
      v-if="sharing"
      :song="sharing.song"
      :wide="publicWeb && !sharing.song"
      @close="sharing = undefined"
      @played="openSharedPlayer"
    />
    <div v-if="downloads.notice" class="download-notice" role="status">{{ downloads.notice }}</div>
    <div v-if="aboutOpen" class="modal" @click.self="aboutOpen = false">
      <section role="dialog" aria-modal="true" aria-label="关于听见">
        <button aria-label="关闭说明" @click="aboutOpen = false" class="close"><X /></button
        ><span class="modal-mark"><Waves /></span>
        <h2>简单一点，听见更多</h2>
        <p>作者：DataShare</p>
        <p>这是个人使用的轻量音乐空间，基于 FastAPI、Vue 和固定版本 musicdl 构建</p>
        <p>
          首页推荐来自热门关键词检索，展示已验证的完整版。搜索直接展示平台结果，点击歌曲时再获取可播放的音源
        </p>
        <button v-if="desktop" class="outline" @click="openAuxiliary('diagnostics')">
          服务检查与播放事件
        </button>
        <button class="primary" @click="aboutOpen = false">知道了<Check :size="15" /></button>
      </section>
    </div>
  </div>
</template>
<style scoped>
.hero .catalog-detail {
  width: 52%;
  height: 100%;
  overflow: auto;
  overflow-wrap: anywhere;
}
.catalog-detail h1,
.catalog-detail p {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.catalog-detail h1 {
  font-size: clamp(22px, 3vw, 30px);
  line-height: 1.3;
}
.catalog-detail .primary {
  min-height: 44px;
  padding: 0 20px;
  font-size: 15px;
}
.catalog-detail small,
.catalog-detail p {
  color: #425f50;
  font-size: 0.875rem;
  letter-spacing: normal;
}
.catalog-detail p {
  margin-bottom: 0.4rem;
}
@media (max-width: 580px) {
  .hero .catalog-detail {
    width: 80%;
  }
}
.side-avatar {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  object-fit: cover;
}
.desktop-search-entry {
  margin: 12px 0 4px;
}
.desktop-search-hints {
  margin-block: 16px;
}
.desktop-search-hints h3 {
  margin: 12px 0 8px;
  font-size: 15px;
}
.search-history-header,
.history-items,
.source-errors {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.search-history-header {
  justify-content: space-between;
}
.history-item {
  display: inline-flex;
  min-width: 0;
  gap: 3px;
  align-items: center;
  border-radius: 9px;
  background: #e7f0e9;
}
.history-item button {
  border: 0;
  background: none;
  color: #245342;
  display: inline-flex;
  align-items: center;
  padding: 7px 9px;
}
.history-item button:first-child {
  overflow: hidden;
  text-overflow: ellipsis;
  overflow-wrap: anywhere;
}
.source-errors {
  color: #7c5341;
  font-size: 13px;
  padding-block: 8px;
}
@media (max-width: 700px) {
  .mobile-nav {
    flex-wrap: wrap;
  }
}
</style>
