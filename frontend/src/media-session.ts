import { onUnmounted, watch } from 'vue'
import type { usePlayer } from './stores/player'

export function useDesktopMediaSession(player: ReturnType<typeof usePlayer>) {
  const media = navigator.mediaSession
  if (!media) return

  const handlers: Partial<Record<MediaSessionAction, MediaSessionActionHandler>> = {
    play: () => {
      if (!player.playing && !player.continuing) void player.toggle()
    },
    pause: () => player.pause(),
    stop: () => player.pause(),
    previoustrack: () => void player.next(-1),
    nexttrack: () => void player.next(1),
    seekto: ({ seekTime }) => {
      if (seekTime !== undefined) player.seek(seekTime)
    },
    seekbackward: ({ seekOffset = 10 }) => player.seek(player.position - seekOffset),
    seekforward: ({ seekOffset = 10 }) => player.seek(player.position + seekOffset),
  }
  const registered: MediaSessionAction[] = []
  for (const [key, handler] of Object.entries(handlers)) {
    const action = key as MediaSessionAction
    try {
      media.setActionHandler(action, handler)
      registered.push(action)
    } catch {
      // WebView2 availability depends on the installed Windows media session.
    }
  }

  const current = () => player.current ?? player.agentTrack
  watch(
    current,
    (song) => {
      const cover = player.current?.cover_url
      if (typeof MediaMetadata !== 'undefined')
        media.metadata = song
          ? new MediaMetadata({
              title: song.title,
              artist: song.artist,
              album: song.album,
              artwork: cover && /^https?:\/\//.test(cover) ? [{ src: cover }] : [],
            })
          : null
    },
    { immediate: true },
  )
  watch(
    () => [current(), player.playing] as const,
    ([song, playing]) => {
      media.playbackState = song ? (playing ? 'playing' : 'paused') : 'none'
    },
    { immediate: true },
  )
  watch(
    () => [player.position, player.duration] as const,
    ([position, duration]) => {
      if (duration > 0 && Number.isFinite(duration))
        media.setPositionState?.({ duration, position: Math.max(0, Math.min(position, duration)) })
      else media.setPositionState?.()
    },
  )
  onUnmounted(() => {
    for (const action of registered) media.setActionHandler(action, null)
    media.metadata = null
    media.playbackState = 'none'
  })
}
