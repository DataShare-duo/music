import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import {
  api,
  post,
  ApiError,
  sourceNames,
  type AgentTrack,
  type Playback,
  type Song,
  type SongList,
} from '../api'
import { restoreSong, sameSong, songKey, wait } from '../desktop-songs'

const continuationBackoff: Record<string, number> = { rate_limited: 60_000, service_busy: 5_000 }

function requestId(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6]! & 0x0f) | 0x40
  bytes[8] = (bytes[8]! & 0x3f) | 0x80
  const hex = [...bytes].map((value) => value.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

export const usePlayer = defineStore('player', () => {
  const current = ref<Song | null>(null)
  const agentTrack = ref<AgentTrack | null>(null)
  const queue = ref<Song[]>([])
  const session = ref<Playback | null>(null)
  const playing = ref(false)
  const loading = ref(false)
  const message = ref('')
  const failed = ref(false)
  const position = ref(0)
  const duration = ref(0)
  const volume = ref(0.7)
  const seekable = ref(false)
  const needsGesture = ref(false)
  const continuing = ref(false)
  const resumeContinuation = ref(false)
  const started = ref<{ id: string; song: Song; sourceName: string; at: number } | null>(null)
  const events = ref<Array<{ at: number; text: string }>>([])
  const hiddenIds = ref(new Set<number>())
  const availabilityRevision = ref(0)
  const hiddenRevisions = new Map<number, number>()
  const kind = computed(() => session.value?.audio_kind || current.value?.audio_kind || 'unknown')
  let audio: HTMLAudioElement | null = null
  let generation = 0
  let recovering = false
  let countedSession: string | null = null
  let desktopEnabled = false
  let publicWeb = false
  let continuation: AbortController | null = null
  let pendingSelection: AbortController | null = null
  let playErrorCode = ''
  let recommendations: Song[] = []
  let recommendationsExpire = 0
  let prefetching = false
  const listeners: Array<[string, EventListener]> = []

  function event(text: string) {
    if (desktopEnabled) events.value = [{ at: Date.now(), text }, ...events.value].slice(0, 40)
  }

  function enableDesktop(web = false) {
    desktopEnabled = true
    publicWeb = web
  }

  function rememberRecommendations(items: Song[]) {
    if (desktopEnabled && items.length) {
      recommendations = items
      recommendationsExpire = Date.now() + 90_000
    }
  }

  async function prefetchRecommendations() {
    if (prefetching || recommendationsExpire > Date.now()) return
    const revision = availabilityRevision.value
    prefetching = true
    try {
      const result = await api<SongList>('/home')
      restoreVerified(result.items, revision)
      rememberRecommendations(result.items)
    } catch {
      // Recommendation prefetch never alters the current playback.
    } finally {
      prefetching = false
    }
  }

  function listen(name: string, callback: EventListener) {
    audio?.addEventListener(name, callback)
    listeners.push([name, callback])
  }

  function attach(element: HTMLAudioElement) {
    if (audio) detach()
    audio = element
    audio.volume = volume.value
    listen('playing', () => void onPlaying())
    listen('pause', () => {
      if (playing.value) event('暂停播放')
      playing.value = false
    })
    listen('timeupdate', () => {
      position.value = audio?.currentTime || 0
    })
    listen('durationchange', updateMedia)
    listen('progress', updateMedia)
    listen('waiting', () => {
      if ((session.value || agentTrack.value) && !failed.value && !needsGesture.value)
        loading.value = true
    })
    listen('ended', () => {
      playing.value = false
      if (agentTrack.value) {
        loading.value = false
        return
      }
      if (desktopEnabled) {
        loading.value = false
        event('歌曲自然结束')
        void continueFromHome()
      } else void next(1, true)
    })
    listen('error', () => {
      void recover()
    })
  }

  function updateMedia() {
    duration.value = audio && Number.isFinite(audio.duration) ? audio.duration : 0
    seekable.value = !!audio && audio.seekable.length > 0
  }

  async function onPlaying() {
    if ((!session.value && !agentTrack.value) || !audio || failed.value) return
    playing.value = true
    loading.value = false
    needsGesture.value = false
    message.value = ''
    updateMedia()
    if (!session.value) return
    const id = session.value.id
    if (desktopEnabled && current.value && started.value?.id !== id) {
      started.value = {
        id,
        song: current.value,
        sourceName: session.value.play_source_name || sourceNames[current.value.source],
        at: Date.now(),
      }
      event('开始播放')
      void prefetchRecommendations()
    }
    if (countedSession === id) return
    countedSession = id
    try {
      await post(`/playbacks/${id}/started`)
    } catch {
      if (countedSession === id) countedSession = null
    }
  }

  async function tryPlay(token: number, inRecovery = false) {
    if (!audio || token !== generation) return
    try {
      await audio.play()
    } catch (error) {
      if (token !== generation || (error as DOMException).name === 'AbortError') return
      if ((error as DOMException).name === 'NotAllowedError') {
        loading.value = false
        needsGesture.value = true
        message.value = '浏览器需要你的确认，点击播放继续'
      } else if (recovering) {
        // The media error handler owns recovery; do not race its request
        if (!inRecovery) return
        if (audio.error) throw new Error('刷新后音频仍不可播放，请切换来源或稍后重试')
      } else if (audio.error) {
        await recover()
      } else {
        loading.value = false
        message.value = '暂时无法播放，请点击重试'
        failed.value = true
      }
    }
  }

  function restoreVerified(songs: Song[], requestRevision: number) {
    for (const song of songs) {
      if ((hiddenRevisions.get(song.id) ?? Infinity) <= requestRevision) {
        hiddenRevisions.delete(song.id)
        hiddenIds.value.delete(song.id)
      }
    }
  }

  function hideSong(id: number) {
    hiddenRevisions.set(id, ++availabilityRevision.value)
    hiddenIds.value = new Set([...hiddenIds.value, id])
    const selected = current.value?.id === id
    if (!selected || !publicWeb) queue.value = queue.value.filter((item) => item.id !== id)
    if (selected) {
      audio?.pause()
      if (!publicWeb) current.value = null
      session.value = null
    }
  }

  function prepareSelection(song: Song | null) {
    audio?.pause()
    session.value = null
    agentTrack.value = null
    audio?.removeAttribute('src')
    audio?.load()
    current.value = song
    position.value = duration.value = 0
    seekable.value = false
    loading.value = true
    playing.value = failed.value = needsGesture.value = false
    recovering = false
    countedSession = null
    playErrorCode = ''
  }

  async function openAgentTrack(source: string, trackId: string, playNow = true) {
    if (!publicWeb || !audio) return
    pendingSelection?.abort()
    cancelContinuation()
    resumeContinuation.value = false
    const token = ++generation
    prepareSelection(null)
    queue.value = []
    message.value = '正在打开歌曲…'
    const selection = new AbortController()
    pendingSelection = selection
    try {
      const query = new URLSearchParams({ s: source, t: trackId })
      const track = await api<AgentTrack>(`/agent/track?${query}`, { signal: selection.signal })
      if (token !== generation || !audio) return
      agentTrack.value = track
      if (track.playback !== 'available') {
        loading.value = false
        message.value = track.playback === 'catalog' ? '' : '这首歌曲暂无可播放的音频'
        return
      }
      const s = encodeURIComponent(track.source)
      const t = encodeURIComponent(track.source_track_id)
      audio.src = `/mcp-media/${s}/${t}`
      if (playNow) await tryPlay(token)
      else {
        loading.value = false
        message.value = ''
      }
    } catch (error) {
      if (token !== generation) return
      loading.value = false
      message.value = (error as Error).message
    } finally {
      if (token === generation) pendingSelection = null
    }
  }

  async function play(
    song: Song,
    songs?: Song[],
    automatic?: AbortSignal,
    deferClick = !!automatic,
  ) {
    if (automatic?.aborted) return
    pendingSelection?.abort()
    if (!automatic) {
      cancelContinuation()
      resumeContinuation.value = false
    }
    const token = ++generation
    const requestRevision = availabilityRevision.value
    if (songs) queue.value = [...songs]
    prepareSelection(song)
    event('切换歌曲 · ' + song.title)
    message.value = '正在实时获取音乐链接…'
    try {
      let selected = song
      const selection = new AbortController()
      pendingSelection = selection
      const signal = automatic ?? selection.signal
      if (!publicWeb && song.id === 0) {
        selected = await restoreSong(
          song,
          signal,
          (progress) => {
            if (token === generation && progress) message.value = progress
          },
          true,
        )
        if (token !== generation) return
        current.value = selected
      }
      const data = { client_request_id: requestId() }
      let result: Playback
      if (publicWeb && song.id === 0) {
        result = await post<Playback>(
          '/web/songs/search/playbacks',
          {
            ...data,
            source: song.source,
            source_track_id: song.source_track_id,
            title: song.title,
            artist: song.artist,
            duration: song.duration,
          },
          { signal },
        )
      } else {
        const path = (deferClick ? '/desktop' : '') + '/songs/' + selected.id + '/playbacks'
        result = deferClick
          ? await post<Playback>(path, { ...data, defer_click: true }, { signal: automatic })
          : await post<Playback>(path, data)
      }
      if (token !== generation || !audio) return
      if (result.audio_kind === 'full' && selected.id > 0)
        restoreVerified([selected], requestRevision)
      session.value = result
      message.value = ''
      audio.src = result.stream_url
      await tryPlay(token)
    } catch (error) {
      if (token !== generation) return
      const apiError = error as Error & { code?: string; songId?: number }
      if (current.value?.id && apiError.code === 'full_audio_unavailable' && apiError.songId)
        hideSong(apiError.songId)
      playErrorCode = apiError.code || ''
      event('播放请求未成功')
      message.value =
        song.id === 0 &&
        song.previewOnly &&
        ['full_audio_unavailable', 'recording_unavailable'].includes(playErrorCode)
          ? '当前版本有收听限制，暂未找到可播放的完整版'
          : apiError.message
      loading.value = false
      failed.value = true
    } finally {
      if (token === generation) pendingSelection = null
    }
  }

  async function recover() {
    if (!audio || failed.value) return
    if (agentTrack.value?.playback === 'available') {
      loading.value = playing.value = needsGesture.value = false
      failed.value = true
      message.value = '当前音频暂时无法播放，点击重试'
      return
    }
    if (!session.value || recovering) return
    const token = generation
    const id = session.value.id
    const resumeAt = position.value
    recovering = true
    loading.value = true
    event('检查播放链接')
    message.value = '正在检查并刷新播放链接…'
    try {
      const mediaCode = audio.error?.code
      const latest = await api<Playback>(`/playbacks/${id}`)
      if (token !== generation) return
      if (latest.error)
        throw new ApiError(
          latest.error.code,
          latest.error.message,
          latest.id,
          latest.song_id,
          latest.error.code === 'full_audio_unavailable',
        )
      if (mediaCode === 3 || (mediaCode === 4 && latest.state !== 'failed')) {
        throw new Error('浏览器无法解码当前音频，请切换音乐来源')
      }
      const result =
        latest.link_version !== session.value!.link_version
          ? latest
          : await post<Playback>(`/playbacks/${id}/refresh`, {
              expected_version: latest.link_version,
            })
      if (token !== generation) return
      session.value = result
      const element = audio
      if (resumeAt > 0) {
        element.addEventListener(
          'loadedmetadata',
          () => {
            if (token === generation && Number.isFinite(element.duration)) {
              element.currentTime = Math.min(resumeAt, Math.max(0, element.duration - 0.1))
            }
          },
          { once: true },
        )
      }
      element.src = result.stream_url
      element.load()
      message.value = ''
      await tryPlay(token, true)
    } catch (error) {
      if (token !== generation) return
      const apiError = error as Error & { code?: string; songId?: number }
      if (current.value?.id && apiError.code === 'full_audio_unavailable' && apiError.songId)
        hideSong(apiError.songId)
      playErrorCode = apiError.code || ''
      event('音频恢复失败')
      message.value = apiError.message
      loading.value = playing.value = false
      failed.value = true
    } finally {
      if (token === generation) recovering = false
    }
  }

  function cancelContinuation() {
    continuation?.abort()
    continuation = null
    continuing.value = false
  }

  function pause() {
    if (continuing.value) {
      cancelContinuation()
      generation++
      session.value = null
      audio?.removeAttribute('src')
      audio?.load()
      loading.value = playing.value = false
      resumeContinuation.value = true
      message.value = '已暂停自动续播，点击播放可继续'
      event('暂停自动续播')
    }
    audio?.pause()
  }

  async function continueFromHome() {
    if (continuation || !audio) return
    const controller = new AbortController()
    const { signal } = controller
    continuation = controller
    continuing.value = loading.value = true
    resumeContinuation.value = true
    const last = current.value ? songKey(current.value) : ''
    const rejected = new Map<string, number>()
    try {
      while (!signal.aborted) {
        message.value = '正在获取下一首推荐'
        const usable = (items: Song[]) =>
          items.filter(
            (song) =>
              !hiddenIds.value.has(song.id) && (rejected.get(songKey(song)) || 0) <= Date.now(),
          )
        let items = recommendationsExpire > Date.now() ? usable(recommendations) : []
        if (!items.length) {
          const revision = availabilityRevision.value
          let result: SongList
          try {
            result = await api<SongList>('/home?refill=true', { signal })
          } catch (error) {
            const code = error instanceof ApiError ? error.code : ''
            const delay = continuationBackoff[code]
            if (!delay) throw error
            message.value = '服务繁忙，稍后继续获取推荐'
            await wait(delay, signal)
            continue
          }
          signal.throwIfAborted()
          if (result.collection_failed) throw new Error(result.message || '推荐采集连接失败')
          restoreVerified(result.items, revision)
          rememberRecommendations(result.items)
          items = usable(result.items)
          if (!items.length) {
            message.value = '正在验证推荐歌曲，可暂停等待'
            await wait(Math.min(60, Math.max(3, result.retry_after || 3)) * 1000, signal)
            continue
          }
        }
        const alternatives = items.filter((song) => songKey(song) !== last)
        const pool = alternatives.length ? alternatives : items
        const song = pool[Math.floor(Math.random() * pool.length)]!
        await play(song, items, signal)
        signal.throwIfAborted()
        if (!failed.value) {
          resumeContinuation.value = false
          return
        }
        if (['network_error', 'upstream_network', 'upstream_timeout'].includes(playErrorCode))
          throw new Error(message.value)
        rejected.set(songKey(song), Date.now() + 60_000)
        if (rejected.size > 200) rejected.delete(rejected.keys().next().value!)
        loading.value = true
        await wait(continuationBackoff[playErrorCode] || 750, signal)
      }
    } catch (error) {
      if (!signal.aborted) {
        message.value = (error as Error).message + '，点击播放重试'
        event('自动续播暂时停止')
      }
    } finally {
      if (continuation === controller) {
        cancelContinuation()
        loading.value = false
      }
    }
  }

  async function toggle() {
    if (!audio) return
    if (continuing.value) {
      pause()
      return
    }
    if (resumeContinuation.value) {
      await continueFromHome()
      return
    }
    const agentPlayable = agentTrack.value?.playback === 'available'
    if (!current.value && !agentPlayable) return
    if (current.value && (failed.value || !session.value)) {
      await play(current.value)
      return
    }
    if (playing.value) {
      pause()
      return
    }
    if (agentPlayable && failed.value) {
      failed.value = false
      audio.load()
    }
    message.value = ''
    await tryPlay(generation)
  }

  async function next(direction: number, automatic = false) {
    if (!current.value || !queue.value.length) return
    const index = queue.value.findIndex((song) => sameSong(song, current.value))
    const target = index + direction
    if (automatic && target >= queue.value.length) return
    const song = queue.value[(target + queue.value.length) % queue.value.length]
    if (song && (!desktopEnabled || !sameSong(song, current.value))) await play(song)
  }

  function seek(value: number) {
    if (audio && seekable.value && Number.isFinite(value))
      audio.currentTime = Math.max(0, Math.min(duration.value || value, value))
  }
  function setVolume(value: number) {
    volume.value = value
    if (audio) audio.volume = value
  }
  function detach() {
    cancelContinuation()
    pendingSelection?.abort()
    generation++
    audio?.pause()
    for (const [name, callback] of listeners) audio?.removeEventListener(name, callback)
    listeners.length = 0
    audio = null
  }

  return {
    current,
    agentTrack,
    queue,
    session,
    playing,
    loading,
    message,
    failed,
    position,
    duration,
    volume,
    seekable,
    needsGesture,
    continuing,
    resumeContinuation,
    started,
    events,
    kind,
    hiddenIds,
    availabilityRevision,
    restoreVerified,
    rememberRecommendations,
    enableDesktop,
    attach,
    openAgentTrack,
    play,
    toggle,
    pause,
    next,
    seek,
    setVolume,
    detach,
    hideSong,
  }
})
