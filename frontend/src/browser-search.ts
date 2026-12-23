import { api, appSources, type Song, type SongList } from './api'
import type { SavedSong } from './desktop-songs'

const browserSources = ['kuwo', 'netease', 'kugou'] as const
const directSources = ['kuwo', 'kugou'] as const
type SearchSource = (typeof browserSources)[number]
type Payloads = Partial<Record<SearchSource, unknown>>
type Data = Record<string, unknown>

interface ExtensionRuntime {
  lastError?: { message?: string }
  sendMessage(
    id: string,
    message: { type: string; keyword: string; page: number },
    reply: (value?: { providers?: Payloads }) => void,
  ): void
}

const extensionId = 'kofabompeogllhemihfbllgiokdmibbd'
const pageSize = 4
const singleSourcePageSize = 20

const object = (value: unknown): Data =>
  value && typeof value === 'object' && !Array.isArray(value) ? (value as Data) : {}

function extensionSearch(keyword: string, page: number, signal: AbortSignal) {
  const runtime = (window as Window & { chrome?: { runtime?: ExtensionRuntime } }).chrome?.runtime
  if (!runtime?.sendMessage) return Promise.resolve(undefined)
  return new Promise<Payloads | undefined>((resolve, reject) => {
    signal.throwIfAborted()
    const cancel = () => {
      clearTimeout(timer)
      reject(signal.reason)
    }
    const finish = (providers?: Payloads) => {
      signal.removeEventListener('abort', cancel)
      clearTimeout(timer)
      resolve(providers)
    }
    const timer = setTimeout(finish, 9000)
    signal.addEventListener('abort', cancel, { once: true })
    try {
      runtime.sendMessage(extensionId, { type: 'tingjian-search-v1', keyword, page }, (response) =>
        finish(runtime.lastError ? undefined : response?.providers),
      )
    } catch {
      finish()
    }
  })
}

function providerFrame(
  source: (typeof directSources)[number],
  keyword: string,
  page: number,
  signal: AbortSignal,
) {
  return new Promise<unknown>((resolve, reject) => {
    signal.throwIfAborted()
    const frame = document.createElement('iframe')
    frame.hidden = true
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.setAttribute('credentialless', '')
    frame.src =
      `/local-search/${source}-frame.html#` +
      new URLSearchParams({ q: keyword, page: String(page) })
    const tidy = () => {
      clearTimeout(timer)
      window.removeEventListener('message', receive)
      signal.removeEventListener('abort', cancel)
      frame.remove()
    }
    const cancel = () => {
      tidy()
      reject(signal.reason)
    }
    const receive = (event: MessageEvent) => {
      if (
        event.source !== frame.contentWindow ||
        event.origin !== 'null' ||
        event.data?.type !== `tingjian-${source}-v1`
      )
        return
      tidy()
      resolve(event.data.payload)
    }
    const timer = setTimeout(() => {
      tidy()
      resolve(null)
    }, 8000)
    signal.addEventListener('abort', cancel, { once: true })
    window.addEventListener('message', receive)
    document.body.append(frame)
  })
}

const entities: Record<string, string> = {
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  '#39': "'",
}
const text = (value: unknown) =>
  typeof value === 'string'
    ? value
        .replace(/<\/?em>/gi, '')
        .replace(/&(amp|lt|gt|quot|apos|#39);/g, (ref, name: string) => entities[name] ?? ref)
        .trim()
    : ''

function normalizeSong(source: SearchSource, value: unknown): Song | null {
  const row = object(value)
  const album = object(row.al || row.album)
  const artists = row.ar || row.artists
  const fields = {
    kuwo: {
      id: text(row.MUSICRID || row.musicrid).replace(/^MUSIC_/, ''),
      title: row.SONGNAME || row.NAME || row.name,
      artist: row.ARTIST,
      album: row.ALBUM,
      cover: row.hts_MVPIC || row.albumpic,
      duration: Number(row.DURATION),
    },
    netease: {
      id: String(row.id ?? ''),
      title: row.name,
      artist: Array.isArray(artists)
        ? artists
            .map((person) => text(object(person).name))
            .filter(Boolean)
            .join(', ')
        : '',
      album: album.name,
      cover: album.picUrl,
      duration: Number(row.dt || row.duration) / 1000,
    },
    kugou: {
      id: text(row.FileHash || row.HQFileHash || row.Hash),
      title: row.SongName || row.OriSongName,
      artist: row.SingerName,
      album: row.AlbumName,
      cover: text(object(row.trans_param).union_cover).replace('{size}', '300'),
      duration: Number(row.Duration || row.ResDuration),
    },
  }[source]
  const title = text(fields.title)
  if (!/^[A-Za-z0-9_-]{1,100}$/.test(fields.id) || !title) return null
  const cover = text(fields.cover)
  return browserSong(
    {
      source,
      source_track_id: fields.id,
      title,
      artist: text(fields.artist) || '未知歌手',
      album: text(fields.album),
      cover_url: cover.startsWith('https://') ? cover : '',
      duration: Number.isFinite(fields.duration) && fields.duration > 0 ? fields.duration : 0,
    },
    source === 'kuwo' && String(object(row.payInfo).listen_fragment) === '1',
  )
}

export function browserSong(song: SavedSong, previewOnly = false): Song {
  return {
    ...song,
    id: 0,
    created_at: '',
    updated_at: '',
    click_count: 0,
    listen_count: 0,
    audio_kind: 'unknown',
    previewOnly,
  }
}

function trackRows(source: SearchSource, payload: unknown): unknown[] | null {
  const data = object(payload)
  if (source === 'kuwo') {
    return Array.isArray(data.abslist) ? data.abslist : Number(data.TOTAL) === 0 ? [] : null
  }
  if (source === 'netease' && data.code === 200) {
    const result = object(data.result)
    return Array.isArray(result.songs) ? result.songs : result.songCount === 0 ? [] : null
  }
  const lists = source === 'kugou' && data.status === 1 && object(data.data).lists
  return Array.isArray(lists) ? lists : null
}

function localSongList(
  payloads: Payloads,
  selected: readonly SearchSource[],
  page: number,
): SongList {
  const results = selected.map((source) => {
    const rows = trackRows(source, payloads[source])
    const songs = new Map<string, Song>()
    for (const row of rows?.slice(0, pageSize) ?? []) {
      const song = normalizeSong(source, row)
      if (song) songs.set(song.source_track_id, song)
    }
    return {
      source,
      songs: [...songs.values()],
      failed: rows === null,
      more: (rows?.length ?? 0) >= pageSize,
    }
  })
  const items = interleave(results.map((result) => result.songs))
  return {
    items,
    count: items.length,
    page,
    stale: false,
    refreshing: false,
    updated_at: null,
    message: null,
    has_more: page < 100 && results.some((result) => result.more),
    collection_failed: results.every((result) => result.failed),
    search_sources: results.map(({ source, songs, failed }) => ({
      source,
      count: songs.length,
      status: failed ? 'error' : 'ok',
      stale: false,
    })),
  }
}

function interleave(groups: Song[][]) {
  const items: Song[] = []
  for (let index = 0; index < pageSize; index++) {
    for (const songs of groups) {
      if (songs[index]) items.push(songs[index])
    }
  }
  return items
}

export async function searchFromBrowser(
  keyword: string,
  page: number,
  signal: AbortSignal,
  onProgress: (partial: SongList) => void,
) {
  const payloads = await extensionSearch(keyword, page, signal)
  signal.throwIfAborted()
  if (payloads && typeof payloads === 'object') return localSongList(payloads, browserSources, page)

  const results: Payloads = {}
  await Promise.all(
    directSources.map(async (source) => {
      results[source] = await providerFrame(source, keyword, page, signal)
      signal.throwIfAborted()
      const ready = directSources.filter((name) => Object.hasOwn(results, name))
      if (ready.length < directSources.length) {
        const partial = localSongList(results, ready, page)
        if (partial.items.length) onProgress({ ...partial, refreshing: true })
      }
    }),
  )
  return localSongList(results, directSources, page)
}

export async function supplementSearch(local: SongList, keyword: string, signal: AbortSignal) {
  const ready = local.search_sources?.filter((row) => row.status === 'ok') ?? []
  const missing = appSources.filter((source) => !ready.some((row) => row.source === source))
  if (!missing.length) return local

  // A single-source API page holds five consecutive four-song groups.
  const offset = (local.page - 1) * pageSize
  const single = missing.length === 1
  const page = single ? Math.floor(offset / singleSourcePageSize) + 1 : local.page
  const query = new URLSearchParams({ q: keyword, page: String(page) })
  if (ready.length) query.set('source', missing.join(','))
  const cloud = await api<SongList>('/search?' + query, { signal })
  if (!ready.length) return cloud

  const start = single ? offset % singleSourcePageSize : 0
  const groups = appSources.map((source) => {
    const list = missing.includes(source) ? cloud : local
    const songs = list.items.filter((song) => song.source === source)
    return list === cloud ? songs.slice(start, start + pageSize) : songs
  })
  const items = interleave(groups)
  const search_sources: SongList['search_sources'] = appSources.map((source, index) => {
    const status =
      ready.find((row) => row.source === source) ??
      cloud.search_sources?.find((row) => row.source === source)
    if (status) return status
    return {
      source,
      count: groups[index].length,
      status: cloud.refreshing ? 'pending' : cloud.stale ? 'error' : 'ok',
      stale: cloud.stale && groups[index].length > 0,
    }
  })
  return {
    ...cloud,
    items,
    count: items.length,
    page: local.page,
    search_sources,
    has_more:
      local.page < 100 &&
      (local.has_more || cloud.has_more || (single && cloud.items.length > start + pageSize)),
    message: cloud.refreshing || cloud.stale ? cloud.message : null,
  }
}
