import { post, sourceNames, type Song, type Source } from './api'

export type SavedSong = Pick<
  Song,
  'source' | 'source_track_id' | 'title' | 'artist' | 'album' | 'cover_url' | 'duration'
>

export const songKey = (song: SavedSong) => [song.source, song.source_track_id].join(':')

export function sameSong(a: Song, b: Song | null | undefined) {
  if (!b) return false
  return a.id > 0 && b.id > 0 ? a.id === b.id : songKey(a) === songKey(b)
}

export function savedSong(song: SavedSong): SavedSong {
  const { source, source_track_id, title, artist, album, cover_url, duration } = song
  return { source, source_track_id, title, artist, album, cover_url, duration }
}

export function shareCode(song: SavedSong) {
  const query = new URLSearchParams({
    s: song.source,
    t: song.source_track_id,
    q: song.title.slice(0, 100),
    a: song.artist.slice(0, 200),
  })
  return 'tingjian://song?' + query.toString()
}

export function readShareCode(value: string): SavedSong | null {
  const text = value.trim()
  if (text.length > 8192) return null
  const embedded = text.match(
    /(?:tingjian:\/\/song|https:\/\/music-share\.bot\.cd\/song|\/pages\/song\/index)\?([^\s]+)/,
  )?.[1]
  const query = new URLSearchParams(embedded || text)
  const source = query.get('s') as Source
  const source_track_id = query.get('t') || ''
  const title = query.get('q')?.trim().slice(0, 100) || ''
  if (!Object.hasOwn(sourceNames, source) || !/^[-\w]{1,100}$/.test(source_track_id) || !title)
    return null
  const artist = query.get('a')?.trim().slice(0, 200) || '未知歌手'
  return { source, source_track_id, title, artist, album: '', cover_url: '', duration: 0 }
}

export function wait(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    signal.throwIfAborted()
    const cancel = () => {
      clearTimeout(timer)
      reject(signal.reason)
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', cancel)
      resolve()
    }, ms)
    signal.addEventListener('abort', cancel, { once: true })
  })
}

export async function restoreSong(
  song: SavedSong,
  signal: AbortSignal,
  progress: (message: string) => void,
  metadataOnly = false,
) {
  const body = {
    source: song.source,
    source_track_id: song.source_track_id,
    query_hint: song.title.slice(0, 100),
    ...(metadataOnly ? { metadata_only: true } : {}),
  }
  for (let attempt = 0; attempt < 12; attempt++) {
    signal.throwIfAborted()
    const result = await post<{
      status: 'available' | 'pending' | 'unavailable'
      song: Song | null
      message: string
    }>('/desktop/songs/restore', body, { signal })
    signal.throwIfAborted()
    if (result.status === 'available' && result.song && songKey(result.song) === songKey(song))
      return result.song
    if (result.status !== 'pending')
      throw new Error(result.message || '歌曲暂不可播放，原有记录仍保留')
    progress(result.message)
    await wait(3000, signal)
  }
  throw new Error('完整版仍在验证，请稍后重试')
}
