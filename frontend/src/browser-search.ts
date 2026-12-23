import type { Song, SongList } from './api'

const sources = ['kuwo', 'netease', 'kugou'] as const
type SearchSource = (typeof sources)[number]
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

function kugouFrame(keyword: string, page: number, signal: AbortSignal) {
  return new Promise<unknown>((resolve, reject) => {
    signal.throwIfAborted()
    const frame = document.createElement('iframe')
    frame.hidden = true
    frame.setAttribute('sandbox', 'allow-scripts')
    frame.setAttribute('credentialless', '')
    frame.src =
      '/local-search/kugou-frame.html#' + new URLSearchParams({ q: keyword, page: String(page) })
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
        event.data?.type !== 'tingjian-kugou-v1'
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
  return {
    id: 0,
    source,
    source_track_id: fields.id,
    title,
    artist: text(fields.artist) || '未知歌手',
    album: text(fields.album),
    cover_url: cover.startsWith('https://') ? cover : '',
    duration: Number.isFinite(fields.duration) && fields.duration > 0 ? fields.duration : 0,
    created_at: '',
    updated_at: '',
    click_count: 0,
    listen_count: 0,
    audio_kind: 'unknown',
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

export function localSongList(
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
  const items: Song[] = []
  for (let index = 0; index < pageSize; index++) {
    for (const { songs } of results) {
      const song = songs[index]
      if (song) items.push(song)
    }
  }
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

export async function searchFromBrowser(keyword: string, page: number, signal: AbortSignal) {
  const payloads = await extensionSearch(keyword, page, signal)
  signal.throwIfAborted()
  if (payloads && typeof payloads === 'object')
    return { data: localSongList(payloads, sources, page), scope: 'all' as const }
  const payload = await kugouFrame(keyword, page, signal)
  return { data: localSongList({ kugou: payload }, ['kugou'], page), scope: 'kugou' as const }
}
