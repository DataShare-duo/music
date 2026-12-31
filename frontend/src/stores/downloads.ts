import { ref } from 'vue'
import { defineStore } from 'pinia'
import { api, ApiError, type AgentTrack } from '../api'

export type DownloadTrack = Pick<AgentTrack, 'source' | 'source_track_id' | 'title'> &
  Partial<Pick<AgentTrack, 'artist' | 'duration'>>
type Recording = DownloadTrack & { artist: string }
type Result = { saved?: boolean; error?: string }
type RecordingPage = { recordings: Recording[]; has_more: boolean; configured?: boolean }
type DesktopDownloads = {
  choose_download_library: () => Promise<Result>
  local_downloads: (page: number) => Promise<RecordingPage & Result>
  save_local_song: (
    source: string,
    id: string,
    title: string,
    artist: string,
    duration: number,
  ) => Promise<Result>
}

const desktopBridge = () =>
  (window as Window & { pywebview?: { api: DesktopDownloads } }).pywebview?.api

export const downloadResource = (track: DownloadTrack) =>
  '/song-downloads/' +
  encodeURIComponent(track.source) +
  '/' +
  encodeURIComponent(track.source_track_id)

export const useDownloads = defineStore('downloads', () => {
  const notice = ref('')
  const pending = ref('')
  const local = ref(false)
  let timer: ReturnType<typeof setTimeout> | undefined

  function report(message: string) {
    clearTimeout(timer)
    notice.value = message
    if (message) timer = setTimeout(() => (notice.value = ''), 6500)
  }

  async function start(track: DownloadTrack) {
    if (pending.value) return
    const path = downloadResource(track)
    pending.value = path
    report('')
    try {
      if (local.value) {
        const bridge = desktopBridge()
        if (!bridge) {
          report('桌面下载服务正在启动，请稍后重试')
          return
        }
        const result = await bridge.save_local_song(
          track.source,
          track.source_track_id,
          track.title,
          track.artist ?? '',
          track.duration ?? 0,
        )
        if (result.error) report(result.error)
        else if (result.saved) report('歌曲已保存 · ' + track.title)
        return
      }
      const file = await api<{ file_name: string }>(path + '/info')
      const link = document.createElement('a')
      link.href = '/api' + path
      link.download = file.file_name
      document.body.append(link)
      link.click()
      link.remove()
      report('已交给系统下载 · ' + track.title)
    } catch (error) {
      if (!local.value && error instanceof ApiError && error.code === 'download_unavailable') {
        report('听见暂无这首歌的下载文件')
      } else {
        report(error instanceof ApiError ? error.message : '无法获取下载文件，请稍后重试')
      }
    } finally {
      pending.value = ''
    }
  }

  async function recordings(page: number): Promise<RecordingPage> {
    const data = await desktopBridge()?.local_downloads(page)
    if (!data) return { recordings: [], has_more: false }
    if (data.error) throw new ApiError('local_library', data.error)
    return data
  }

  async function chooseLibrary() {
    const bridge = desktopBridge()
    if (!bridge) {
      report('桌面下载服务正在启动，请稍后重试')
      return false
    }
    try {
      const result = await bridge.choose_download_library()
      if (result.error) report(result.error)
      return !!result.saved
    } catch {
      report('无法打开本地曲库，请重试')
      return false
    }
  }

  return { notice, pending, local, start, recordings, chooseLibrary }
})
