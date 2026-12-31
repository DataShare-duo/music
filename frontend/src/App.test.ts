import { createApp, nextTick, type App as VueApp } from 'vue'
import { createPinia, type Pinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App.vue'
import { api, ApiError, type Song, type SongList } from './api'
import { searchFromBrowser, supplementSearch } from './browser-search'
import { usePlayer } from './stores/player'

vi.mock('./api', async (original) => ({ ...(await original<object>()), api: vi.fn() }))
vi.mock('./browser-search', async (original) => ({
  ...(await original<object>()),
  searchFromBrowser: vi.fn(),
}))
const track: Song = {
  id: 1,
  source: 'soda',
  source_track_id: '1',
  title: '测试歌曲',
  artist: '歌手',
  album: '专辑',
  cover_url: '',
  duration: 240,
  created_at: '',
  updated_at: '',
  click_count: 0,
  listen_count: 0,
  audio_kind: 'full',
  play_source: 'netease',
  play_source_name: '网易云音乐',
}
const list: SongList = {
  items: [track],
  count: 1,
  stale: false,
  refreshing: false,
  message: null,
  page: 1,
  has_more: false,
  updated_at: null,
  verification_total: 1,
  verification_available: 1,
  verification_pending: 0,
}
let app: VueApp, pinia: Pinia, root: HTMLDivElement
beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(searchFromBrowser).mockResolvedValue({
    ...list,
    items: [],
    count: 0,
    search_sources: [
      { source: 'kuwo', status: 'error', count: 0, stale: false },
      { source: 'kugou', status: 'error', count: 0, stale: false },
    ],
    collection_failed: true,
  })
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  vi.mocked(api).mockImplementation(async (path) => (path === '/sources' ? [] : list))
  pinia = createPinia()
  root = document.createElement('div')
  document.body.appendChild(root)
  app = createApp(App).use(pinia)
  app.mount(root)
})
afterEach(() => {
  app.unmount()
  root.remove()
  history.replaceState(null, '', '/')
  vi.restoreAllMocks()
})

async function rendered() {
  await new Promise((resolve) => setTimeout(resolve, 0))
  await nextTick()
}

it('downloads from Web discovery without showing a recordings shelf', async () => {
  app.unmount()
  const selected = { ...track, source: 'kuwo' as const }
  const request = '/song-downloads/kuwo/1/info'
  vi.mocked(api).mockImplementation(async (path) => {
    if (path === request) return { file_name: '测试歌曲.flac' }
    if (path === '/song-downloads?page=1') return { recordings: [selected], has_more: false }
    if (path === '/account/auth/session') return { email: null }
    return { ...list, items: [selected] }
  })
  const save = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    expect(this.pathname).toBe('/api/song-downloads/kuwo/1')
    expect(this.download).toBe('测试歌曲.flac')
  })
  pinia = createPinia()
  app = createApp(App, { desktop: true, cloud: true }).use(pinia)
  app.mount(root)
  await rendered()
  expect(root.querySelector('.recordings')).toBeNull()
  expect(vi.mocked(api)).not.toHaveBeenCalledWith('/song-downloads?page=1')
  const row = root.querySelector<HTMLButtonElement>('.tr .song-download')!
  row.click()
  await rendered()
  expect(save).toHaveBeenCalledTimes(1)
  expect(usePlayer(pinia).current).toBeNull()
  expect(root.querySelector('.download-notice')?.textContent).toContain('已交给系统下载')
  vi.mocked(api).mockRejectedValueOnce(new ApiError('download_unavailable', '这首歌暂无可下载文件'))
  row.click()
  await rendered()
  expect(save).toHaveBeenCalledTimes(1)
  expect(root.querySelector('.download-notice')?.textContent).toContain('听见暂无这首歌的下载文件')
})

it('uses the Windows file picker bridge for both the local library and downloads', async () => {
  app.unmount()
  const local_downloads = vi.fn().mockResolvedValue({
    configured: true,
    recordings: [track],
    has_more: false,
  })
  const save_local_song = vi.fn().mockResolvedValue({ saved: true })
  vi.stubGlobal('pywebview', { api: { local_downloads, save_local_song } })
  try {
    app = createApp(App, { desktop: true, cloud: true, local: true }).use(createPinia())
    app.mount(root)
    await rendered()
    expect(root.querySelector('#recordings-title')?.textContent).toBe('本地曲库')
    expect(local_downloads).toHaveBeenCalledWith(1)
    root.querySelector<HTMLButtonElement>('.tr .song-download')!.click()
    await rendered()
    expect(save_local_song).toHaveBeenCalledWith(
      track.source,
      track.source_track_id,
      track.title,
      track.artist,
      track.duration,
    )
    expect(vi.mocked(api).mock.calls.some(([path]) => path.startsWith('/song-downloads'))).toBe(
      false,
    )
    expect(root.querySelector('.download-notice')?.textContent).toContain('歌曲已保存')
  } finally {
    vi.unstubAllGlobals()
  }
})

describe('full-only discovery UI', () => {
  it('removes the audio column and has six matching table cells', async () => {
    await rendered()
    const header = root.querySelector('.tr.th')!
    expect(header.children.length).toBe(6)
    expect(header.textContent).toContain('全曲时长')
    expect([...header.children].some((node) => node.textContent === '音频')).toBe(false)
    expect(root.querySelector('.tr:not(.th)')!.children.length).toBe(6)
    expect(root.querySelector('.tag')).toBeNull()
    expect(root.querySelector('.toolbar')).toBeNull()
    expect(root.textContent).not.toContain('多源验证 · 仅展示可播放歌曲')
    expect(root.querySelector('.source-col')?.textContent).toContain('网易云音乐')
  })

  it('shows the actual playback source without audio-type labels', async () => {
    await rendered()
    const player = usePlayer(pinia)
    player.current = track
    player.session = {
      id: 'session',
      song_id: 1,
      state: 'ready',
      stream_url: '/api/stream',
      audio_kind: 'full',
      link_version: 1,
      refresh_count: 0,
      expires_at: '',
      error: null,
      play_source: 'netease',
      play_source_name: '网易云音乐',
    }
    await nextTick()
    const footer = root.querySelector('.player')!
    expect(footer.textContent).toContain('网易云音乐')
    for (const label of ['完整音频', '试听', '完整性未知'])
      expect(footer.textContent).not.toContain(label)
  })

  it('keeps hidden songs out of cards and rows, then restores on fresh verified response', async () => {
    await rendered()
    const player = usePlayer(pinia)
    player.hideSong(1)
    await nextTick()
    expect(root.querySelector('.song')).toBeNull()
    expect(root.querySelector('.featured')).toBeNull()
    window.dispatchEvent(new Event('focus'))
    await rendered()
    expect(root.querySelector('.song')).not.toBeNull()
    expect(player.hiddenIds.has(1)).toBe(false)
  })
})

it('retains source selection on search without the removed explanatory strip', async () => {
  await rendered()
  const navigation = [...root.querySelectorAll('aside button')].find((item) =>
    item.textContent?.includes('搜索歌曲'),
  ) as HTMLButtonElement
  navigation.click()
  await rendered()
  const input = root.querySelector('.search-page-form input') as HTMLInputElement
  input.value = '测试'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  root
    .querySelector('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await rendered()
  const toolbar = root.querySelector('.toolbar')!
  expect(toolbar).not.toBeNull()
  expect(
    [...toolbar.querySelectorAll('button')].map((button) => button.textContent?.trim()),
  ).toEqual(['酷我音乐', '网易云音乐', '酷狗音乐', 'Audius', 'Free Music Archive'])
  expect(toolbar.textContent).not.toContain('多源验证')
})

it('desktop submits aggregate searches and keeps the actual five-source rows visible', async () => {
  app.unmount()
  const emptyHistory = { epoch: 0, items: [] }
  vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
    Response.json({
      active: false,
      avatar: '',
      favorite: [],
      like: [],
      search: emptyHistory,
      recent: emptyHistory,
    }),
  )
  const linked = { ...track, play_source: 'qq', play_source_name: 'QQ音乐' } as const
  vi.mocked(api).mockResolvedValue({ ...list, items: [linked] })
  app = createApp(App, { desktop: true }).use(createPinia())
  app.mount(root)
  await rendered()
  const navigation = [...root.querySelectorAll<HTMLButtonElement>('aside button')].find((item) =>
    item.textContent?.includes('搜索歌曲'),
  )!
  navigation.click()
  await nextTick()
  const input = root.querySelector<HTMLInputElement>('.search-page-form input')!
  input.value = '晴天'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  root
    .querySelector('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await rendered()
  expect(api).toHaveBeenCalledWith('/search?q=' + encodeURIComponent('晴天') + '&page=1', {
    signal: expect.any(AbortSignal),
  })
  expect(root.querySelector('.sources')).toBeNull()
  expect(root.querySelector('.source-col')?.textContent).toContain('QQ音乐')
})

it('updates a current row to the actual source returned by the playback session', async () => {
  await rendered()
  const player = usePlayer(pinia)
  player.current = track
  player.session = {
    id: 'new-source',
    song_id: 1,
    state: 'ready',
    stream_url: '/api/stream',
    audio_kind: 'full',
    link_version: 1,
    refresh_count: 0,
    expires_at: '',
    error: null,
    play_source: 'kuwo',
    play_source_name: '酷我音乐',
  }
  await nextTick()
  expect(root.querySelector('.source-col')?.textContent).toContain('酷我音乐')
})

it('does not mistake the original catalog source for an unknown actual source', async () => {
  await rendered()
  vi.mocked(api).mockResolvedValue({
    ...list,
    items: [{ ...track, play_source: null, play_source_name: null }],
  })
  window.dispatchEvent(new Event('focus'))
  await rendered()
  expect(root.querySelector('.source-col')?.textContent?.trim()).toBe('待确认')
})

it('opens search mode and focuses the search input from the sidebar', async () => {
  await rendered()
  const button = [...root.querySelectorAll('aside button')].find((item) =>
    item.textContent?.includes('搜索歌曲'),
  ) as HTMLButtonElement
  button.click()
  await nextTick()
  const input = root.querySelector('.search-page-form input') as HTMLInputElement
  expect(root.querySelector('.workspace > header')).toBeNull()
  expect(input).not.toBeNull()
  expect(document.activeElement).toBe(input)
  expect(root.querySelector('.search-page-form')).not.toBeNull()
  expect(root.querySelector('.toolbar')).not.toBeNull()
})

it('does not send empty searches on navigation, focus, or source changes', async () => {
  await rendered()
  const button = [...root.querySelectorAll('aside button')].find((item) =>
    item.textContent?.includes('搜索歌曲'),
  ) as HTMLButtonElement
  button.click()
  await rendered()
  expect(root.querySelector('.hero')).toBeNull()
  expect(root.querySelector('.song')).toBeNull()
  expect(root.querySelector('.heading h2')?.textContent?.trim()).toBe('搜索歌曲')
  expect(root.querySelector('.empty')?.textContent).toContain('输入关键词开始搜索')
  window.dispatchEvent(new Event('focus'))
  const netease = [...root.querySelectorAll('.sources button')].find(
    (item) => item.textContent?.trim() === '网易云音乐',
  ) as HTMLButtonElement
  netease.click()
  await rendered()
  expect(vi.mocked(api).mock.calls.some(([path]) => path.startsWith('/search'))).toBe(false)
  const input = root.querySelector('.search-page-form input') as HTMLInputElement
  input.value = '周杰伦'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  root
    .querySelector('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await rendered()
  expect(
    vi
      .mocked(api)
      .mock.calls.some(
        ([path]) => path === '/search?q=%E5%91%A8%E6%9D%B0%E4%BC%A6&source=netease&page=1',
      ),
  ).toBe(true)
  expect(root.querySelector('.song')).not.toBeNull()
  const searchCalls = vi
    .mocked(api)
    .mock.calls.filter(([path]) => path.startsWith('/search')).length
  button.click()
  await rendered()
  expect(root.querySelector('.song')).not.toBeNull()
  expect(vi.mocked(api).mock.calls.filter(([path]) => path.startsWith('/search'))).toHaveLength(
    searchCalls,
  )
})

it('ignores a delayed home response after opening the search page', async () => {
  app.unmount()
  let finishHome!: (value: SongList) => void
  vi.mocked(api).mockImplementation((path) =>
    path === '/sources'
      ? Promise.resolve([])
      : new Promise((resolve) => {
          finishHome = resolve
        }),
  )
  app = createApp(App).use(createPinia())
  app.mount(root)
  const button = [...root.querySelectorAll('aside button')].find((item) =>
    item.textContent?.includes('搜索歌曲'),
  ) as HTMLButtonElement
  button.click()
  await nextTick()
  finishHome(list)
  await rendered()
  expect(root.querySelector('.hero')).toBeNull()
  expect(root.querySelector('.song')).toBeNull()
  expect(root.querySelector('.empty')?.textContent).toContain('输入关键词开始搜索')
})

it('removes the top header on both pages and preserves the home shuffle action', async () => {
  await rendered()
  expect(root.querySelector('.workspace > header')).toBeNull()
  expect(root.querySelector('.crumb')).toBeNull()
  expect(root.querySelector('.profile')).toBeNull()
  expect(root.querySelector('.search-page-form')).toBeNull()
  const shuffle = [...root.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === '换一批',
  ) as HTMLButtonElement
  expect(shuffle).toBeDefined()
  const before = vi.mocked(api).mock.calls.filter(([path]) => path === '/home').length
  shuffle.click()
  await rendered()
  expect(vi.mocked(api).mock.calls.filter(([path]) => path === '/home')).toHaveLength(before + 1)
  const navigation = [...root.querySelectorAll('aside button')].find((button) =>
    button.textContent?.includes('搜索歌曲'),
  ) as HTMLButtonElement
  navigation.click()
  await rendered()
  expect(root.querySelector('.workspace > header')).toBeNull()
  expect(root.querySelector('main .search-page-form')).not.toBeNull()
  expect(
    [...root.querySelectorAll('button')].some(
      (button) => button.textContent?.trim() === '返回发现',
    ),
  ).toBe(false)
})

it('submits using the visible search button inside the page content', async () => {
  await rendered()
  const navigation = [...root.querySelectorAll('aside button')].find((button) =>
    button.textContent?.includes('搜索歌曲'),
  ) as HTMLButtonElement
  navigation.click()
  await rendered()
  const form = root.querySelector('main .search-page-form')!
  const input = form.querySelector('input') as HTMLInputElement
  const submit = form.querySelector('button[type="submit"]') as HTMLButtonElement
  expect(submit.textContent?.trim()).toBe('搜索')
  expect(submit.disabled).toBe(true)
  expect(document.activeElement).toBe(input)
  input.value = '四块五'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await nextTick()
  expect(submit.disabled).toBe(false)
  submit.click()
  await rendered()
  expect(
    vi
      .mocked(api)
      .mock.calls.some(
        ([path]) => path === '/search?q=%E5%9B%9B%E5%9D%97%E4%BA%94&source=kuwo&page=1',
      ),
  ).toBe(true)
  expect(root.querySelector('.songs h2')?.textContent).toContain('四块五')
})

it('uses page navigation without interrupting the player', async () => {
  await rendered()
  const player = usePlayer(pinia)
  player.current = track
  player.playing = true
  await nextTick()
  const audio = root.querySelector('audio')
  const buttons = [...root.querySelectorAll('.mobile-nav button')]
  ;(buttons[1] as HTMLButtonElement).click()
  await rendered()
  expect(root.querySelector('.search-page-form')).not.toBeNull()
  ;(buttons[0] as HTMLButtonElement).click()
  await rendered()
  expect(root.querySelector('.hero')).not.toBeNull()
  expect(root.querySelector('.search-page-form')).toBeNull()
  expect(root.querySelector('.workspace > header')).toBeNull()
  expect(root.querySelector('audio')).toBe(audio)
  expect(player.current?.id).toBe(track.id)
  expect(player.playing).toBe(true)
  expect(HTMLMediaElement.prototype.pause).not.toHaveBeenCalled()
})

it('opens Web downloads after sharing without interrupting playback', async () => {
  app.unmount()
  pinia = createPinia()
  app = createApp(App, { desktop: true, cloud: true }).use(pinia)
  app.mount(root)
  const player = usePlayer(pinia)
  player.current = track
  player.playing = true
  await rendered()

  const audio = root.querySelector('audio')
  const pausedBefore = vi.mocked(HTMLMediaElement.prototype.pause).mock.calls.length
  const sidebar = root.querySelector('aside')!
  const share = [...sidebar.querySelectorAll('button')].find((item) =>
    item.textContent?.includes('打开分享'),
  )!
  const downloads = sidebar.querySelector<HTMLAnchorElement>('a[href="/downloads"]')!
  expect(share.nextElementSibling).toBe(downloads)
  expect(root.querySelector('.mobile-nav > :last-child')?.getAttribute('href')).toBe('/downloads')
  downloads.click()
  await nextTick()

  expect(location.pathname).toBe('/downloads')
  expect(downloads.getAttribute('aria-current')).toBe('page')
  expect(document.activeElement?.textContent).toBe('客户端下载')
  expect(root.querySelector('.hero')).toBeNull()
  const packages = [...root.querySelectorAll<HTMLAnchorElement>('.download-list a')]
  const base = 'https://github.com/DataShare-duo/music/releases/download/'
  expect(packages.map((link) => link.href)).toEqual([
    base + 'v0.6.0/Tingjian-Windows-x64-v0.6.0.exe',
    base + 'v0.6.0/Tingjian-Android-v0.6.0-test.apk',
    base + 'v0.6.0/Tingjian-HarmonyOS-v0.6.0-unsigned.hap',
  ])
  expect([...root.querySelectorAll('.client-version')].map((label) => label.textContent)).toEqual([
    'v0.6.0',
    'v0.6.0',
    'v0.6.0',
  ])
  expect(root.querySelector('.download-list')?.textContent).toContain('签名后安装')
  expect(root.querySelector('audio')).toBe(audio)
  expect(player.current?.id).toBe(track.id)
  expect(player.playing).toBe(true)
  expect(HTMLMediaElement.prototype.pause).toHaveBeenCalledTimes(pausedBefore)

  history.back()
  await vi.waitFor(() => expect(root.querySelector('.hero')).not.toBeNull())
  expect(location.pathname).toBe('/')
  history.forward()
  await vi.waitFor(() => expect(root.querySelector('#client-downloads-title')).not.toBeNull())
  expect(location.pathname).toBe('/downloads')
})

it('opens the desktop download page with only the Android and HarmonyOS packages', async () => {
  app.unmount()
  history.replaceState(null, '', '/downloads')
  vi.mocked(api).mockClear()
  app = createApp(App, { desktop: true, cloud: true }).use(createPinia())
  app.mount(root)
  await rendered()
  expect(root.querySelector('#client-downloads-title')?.textContent).toBe('客户端下载')
  expect(vi.mocked(api).mock.calls.some(([path]) => path === '/home')).toBe(false)

  app.unmount()
  history.replaceState(null, '', '/#desktop-key=local-test-key')
  app = createApp(App, { desktop: true, cloud: true, local: true }).use(createPinia())
  app.mount(root)
  const sidebar = root.querySelector('aside')!
  const share = [...sidebar.querySelectorAll('button')].find((item) =>
    item.textContent?.includes('打开分享'),
  )!
  const downloads = sidebar.querySelector<HTMLAnchorElement>('a[href="/downloads"]')!
  expect(share.nextElementSibling).toBe(downloads)
  downloads.click()
  await nextTick()
  expect(location.pathname).toBe('/downloads')
  expect(location.hash).toBe('#desktop-key=local-test-key')
  expect(root.querySelector('#client-downloads-title')?.textContent).toBe('客户端下载')
  const packages = [...root.querySelectorAll<HTMLAnchorElement>('.download-list a')]
  expect(packages.map((item) => item.href.split('/').at(-1))).toEqual([
    'Tingjian-Android-v0.6.0-test.apk',
    'Tingjian-HarmonyOS-v0.6.0-unsigned.hap',
  ])
  expect(packages.every((item) => item.target === '_blank')).toBe(true)
})

it('opens Agent setup with one copyable instruction', async () => {
  app.unmount()
  app = createApp(App, { desktop: true, cloud: true }).use(createPinia())
  app.mount(root)
  await rendered()
  root.querySelector<HTMLAnchorElement>('aside a[href="/agent"]')!.click()
  await nextTick()

  expect(location.pathname).toBe('/agent')
  expect(document.activeElement?.textContent).toBe('Agent 接入')
  expect(root.querySelector('#agent-title')?.textContent).toBe('Agent 接入')
  expect(root.querySelector('#agent-title')?.previousElementSibling?.tagName).toBe('svg')
  expect(root.textContent).not.toContain('连接 MCP')
  expect(root.querySelector<HTMLTextAreaElement>('#agent-instruction')?.value).toBe(
    '请按 https://music-share.bot.cd/SKILL.md 帮我接入听见音乐，接好后随机选 10 首歌，直接在这段对话里显示播放器',
  )
  expect(root.querySelector('.agent-page details')).toBeNull()
  expect(root.textContent).not.toContain('其他接入方式')
  history.back()
  await vi.waitFor(() => expect(location.pathname).toBe('/'))
  await vi.waitFor(() => expect(root.querySelector('.hero')).not.toBeNull())
})

it('opens an Agent track in the homepage player and offers a click when autoplay is blocked', async () => {
  app.unmount()
  history.replaceState(null, '', '/?play=1&s=library&t=demo')
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
  const play = vi.spyOn(HTMLMediaElement.prototype, 'play')
  play.mockRejectedValueOnce(new DOMException('blocked', 'NotAllowedError'))
  play.mockResolvedValue(undefined)
  const request = '/agent/track?s=library&t=demo'
  vi.mocked(api).mockImplementation(async (path) => {
    if (path === request) {
      return {
        source: 'library',
        source_track_id: 'demo',
        title: '试听曲目',
        artist: '测试歌手',
        source_name: '听见公开试听',
        playback: 'available',
      }
    }
    if (path === '/account/auth/session') return { email: null }
    return list
  })
  app = createApp(App, { desktop: true, cloud: true }).use(createPinia())
  app.mount(root)
  await rendered()

  expect(location.pathname).toBe('/')
  expect(root.querySelector('.hero')).not.toBeNull()
  const footer = root.querySelector('.player')!
  expect(footer.querySelector('.now b')?.textContent).toBe('试听曲目')
  expect(footer.querySelector('audio')?.getAttribute('src')).toBe('/mcp-media/library/demo')
  const resume = footer.querySelector<HTMLButtonElement>('.player-message button')!
  expect(resume.textContent).toBe('继续播放')
  const audio = footer.querySelector('audio')!
  audio.dispatchEvent(new Event('waiting'))
  await nextTick()
  const hero = root.querySelector('.catalog-detail')!
  expect(hero.querySelector('h1')?.textContent).toBe('试听曲目')
  const start = hero.querySelector<HTMLButtonElement>('button.primary')!
  expect(start.textContent?.trim()).toBe('继续播放')
  expect(start.disabled).toBe(false)
  start.click()
  expect(play).toHaveBeenCalledTimes(2)
  audio.dispatchEvent(new Event('playing'))
  await nextTick()
  expect(start.textContent?.trim()).toBe('暂停播放')
  expect(footer.querySelector('.player-message')).toBeNull()
  vi.mocked(HTMLMediaElement.prototype.pause).mockClear()
  start.click()
  expect(HTMLMediaElement.prototype.pause).toHaveBeenCalled()
  expect(vi.mocked(api).mock.calls.filter(([path]) => path === request)).toHaveLength(1)
})

it('opens a verified catalog entry with its metadata and returns to discovery', async () => {
  app.unmount()
  history.replaceState(null, '', '/?view=1&s=kuwo&t=duet')
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
  const play = vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined)
  vi.mocked(api).mockImplementation(async (path) => {
    if (path === '/agent/track?s=kuwo&t=duet') {
      return {
        ...track,
        title: '测试合唱',
        artist: '主唱、合作者',
        source: 'kuwo',
        source_track_id: 'duet',
        source_name: '酷我音乐',
        playback: 'catalog',
      }
    }
    if (path === '/account/auth/session') return { email: null }
    return list
  })
  app = createApp(App, { desktop: true, cloud: true }).use(createPinia())
  app.mount(root)
  await rendered()

  const details = root.querySelector('.catalog-detail')!
  expect(details.querySelector('h1')?.textContent).toBe('测试合唱')
  expect(details.textContent).toContain('主唱、合作者')
  expect(details.textContent).toContain('酷我音乐')
  expect(details.textContent).toContain('暂无可播放的录音')
  expect(details.querySelector('.primary')).toBeNull()
  expect(play).not.toHaveBeenCalled()
  details.querySelector('button')!.click()
  await rendered()
  expect(location.search).toBe('')
  expect(root.querySelector('.catalog-detail')).toBeNull()
})

it('waits for the server retry interval on Web search and then renders results', async () => {
  app.unmount()
  vi.useFakeTimers()
  try {
    const search = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError('service_busy', '服务繁忙', undefined, undefined, false, 8),
      )
      .mockResolvedValue(list)
    vi.mocked(api).mockImplementation(async (path) => {
      if (path.startsWith('/search?')) return search(path)
      if (path === '/account/auth/session') return { email: null }
      return list
    })
    app = createApp(App, { desktop: true, cloud: true }).use(createPinia())
    app.mount(root)
    root.querySelectorAll<HTMLButtonElement>('aside > button')[1]!.click()
    await nextTick()
    const form = root.querySelector<HTMLFormElement>('.search-page-form')!
    const input = form.querySelector('input')!
    input.value = '所念皆星河'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await vi.advanceTimersByTimeAsync(0)

    expect(search).toHaveBeenCalledTimes(1)
    expect(root.querySelector('.notice[role="status"]')?.textContent).toContain('稍后自动重试')
    expect(root.querySelector('.empty')).toBeNull()
    window.dispatchEvent(new Event('focus'))
    await vi.advanceTimersByTimeAsync(7999)
    expect(search).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(search).toHaveBeenCalledTimes(2)
    expect(searchFromBrowser).toHaveBeenCalledTimes(1)
    expect(root.querySelector('.song')?.textContent).toContain(track.title)
  } finally {
    vi.useRealTimers()
  }
})

it('merges browser results with the remaining cloud sources', async () => {
  app.unmount()
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ email: null })),
  )
  try {
    app = createApp(App, { desktop: true, cloud: true, local: false }).use(createPinia())
    app.mount(root)
    await rendered()
    const navigation = [...root.querySelectorAll<HTMLButtonElement>('aside button')].find(
      (button) => button.textContent?.includes('搜索歌曲'),
    )!
    navigation.click()
    await nextTick()
    expect(root.querySelector('[aria-label="搜索范围"]')).toBeNull()
    expect(root.textContent).not.toContain('全部音源')
    expect(root.textContent).not.toContain('仅本机')
    expect(root.textContent).not.toContain('扩展')
    const localTrack: Song = {
      ...track,
      id: 0,
      source: 'kugou',
      source_track_id: 'trackhash',
      play_source: null,
      play_source_name: null,
    }
    vi.mocked(searchFromBrowser).mockResolvedValue({
      ...list,
      has_more: true,
      count: 2,
      items: [
        { ...localTrack, source: 'kuwo', source_track_id: '123', title: '另一首歌' },
        localTrack,
      ],
      search_sources: [
        { source: 'kuwo', status: 'ok', count: 1, stale: false },
        { source: 'kugou', status: 'ok', count: 1, stale: false },
      ],
    })
    vi.mocked(api).mockResolvedValue({
      ...list,
      items: [
        { ...track, title: '网易歌曲', source: 'netease' },
        { ...track, id: 81, title: 'Audius song', source: 'audius' },
        { ...track, id: 82, title: 'Archive song', source: 'fma' },
      ],
    })
    const input = root.querySelector<HTMLInputElement>('.search-page-form input')!
    input.value = '本机中文搜索'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()
    root
      .querySelector('form')!
      .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await rendered()
    expect(searchFromBrowser).toHaveBeenCalledWith(
      '本机中文搜索',
      1,
      expect.any(AbortSignal),
      expect.any(Function),
    )
    expect(vi.mocked(api).mock.calls.filter(([url]) => url.startsWith('/search'))).toHaveLength(1)
    expect(api).toHaveBeenCalledWith(expect.stringContaining('&source=netease%2Caudius%2Cfma'), {
      signal: expect.any(AbortSignal),
    })
    expect(root.querySelectorAll('.tr:not(.th)')).toHaveLength(5)
    expect(root.textContent).toContain('网易歌曲')
    expect(root.textContent).toContain('另一首歌')
    expect(root.textContent).toContain('Audius song')
    expect(root.textContent).toContain('Archive song')
  } finally {
    vi.unstubAllGlobals()
  }
})

it('keeps NetEase songs in order across the single-source API page boundary', async () => {
  const direct: SongList = {
    ...list,
    items: [],
    count: 0,
    search_sources: [
      { source: 'kuwo', status: 'ok', count: 0, stale: false },
      { source: 'kugou', status: 'ok', count: 0, stale: false },
      { source: 'audius', status: 'ok', count: 0, stale: false },
      { source: 'fma', status: 'ok', count: 0, stale: false },
    ],
  }
  const catalog = vi.mocked(api)
  catalog.mockClear()
  const songs = Array.from({ length: 22 }, (_, index) => ({
    ...track,
    source: 'netease' as const,
    source_track_id: String(index + 1),
    id: index + 1,
  }))
  catalog.mockResolvedValueOnce({ ...list, items: songs.slice(0, 20), has_more: true })
  catalog.mockResolvedValueOnce({ ...list, items: songs.slice(20), page: 2 })
  const signal = new AbortController().signal
  const fifth = await supplementSearch({ ...direct, page: 5 }, '刀郎', signal)
  const sixth = await supplementSearch({ ...direct, page: 6 }, '刀郎', signal)
  expect(fifth.items.map((item) => item.id)).toEqual([17, 18, 19, 20])
  expect(sixth.items.map((item) => item.id)).toEqual([21, 22])
  expect(sixth.has_more).toBe(false)
  expect(
    catalog.mock.calls.map(([url]) => new URL(url, location.href).searchParams.get('page')),
  ).toEqual(['1', '2'])
})

it('shows unverified songs and keeps search rows after an unavailable playback', async () => {
  app.unmount()
  vi.mocked(api).mockImplementation(async (path) =>
    path === '/account/auth/session'
      ? { email: null }
      : {
          ...list,
          items: [{ ...track, audio_kind: 'unknown', play_source: null, play_source_name: null }],
        },
  )
  pinia = createPinia()
  app = createApp(App, { desktop: true, cloud: true }).use(pinia)
  app.mount(root)
  root.querySelectorAll<HTMLButtonElement>('aside > button')[1]!.click()
  await nextTick()
  const form = root.querySelector<HTMLFormElement>('.search-page-form')!
  const input = form.querySelector('input')!
  input.value = '周杰伦'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await rendered()

  expect(root.querySelector('.song')?.textContent).toContain(track.title)
  expect(root.querySelector('.source-col')?.textContent).toContain('汽水音乐')
  usePlayer(pinia).hideSong(track.id)
  await nextTick()
  expect(root.querySelector('.song')?.textContent).toContain(track.title)
  expect(root.querySelector('.verification-progress')).toBeNull()
})

it('keeps the failed Web selection retryable and shares its original platform ID', async () => {
  app.unmount()
  const song: Song = {
    ...track,
    id: 1855,
    source: 'kuwo',
    source_track_id: '203164',
    title: '西海情歌',
    artist: '刀郎',
    audio_kind: 'unknown',
  }
  const detail = '酷我音乐向当前服务仅返回短音频，暂时无法播放完整版'
  vi.mocked(api).mockImplementation(async (path) =>
    path === '/account/auth/session' ? { email: null } : { ...list, items: [song] },
  )
  vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
  const requests = vi
    .spyOn(globalThis, 'fetch')
    .mockImplementation(async () =>
      Response.json(
        {
          error: {
            code: 'full_audio_unavailable',
            message: detail,
            song_id: song.id,
            hidden: true,
          },
        },
        { status: 409 },
      ),
    )
  pinia = createPinia()
  app = createApp(App, { desktop: true, cloud: true }).use(pinia)
  app.mount(root)
  root.querySelectorAll<HTMLButtonElement>('aside > button')[1]!.click()
  await nextTick()
  const form = root.querySelector<HTMLFormElement>('.search-page-form')!
  const input = form.querySelector('input')!
  input.value = '刀郎'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await rendered()
  root.querySelector<HTMLButtonElement>('.song')!.click()
  await rendered()

  expect(root.querySelector('.player [role="status"]')?.textContent).toContain(detail)
  expect(root.querySelector('.song')?.textContent).toContain(song.title)
  const retry = root.querySelector<HTMLButtonElement>('.player [aria-label="重试播放"]')!
  expect(retry.disabled).toBe(false)
  retry.click()
  await rendered()
  expect(requests.mock.calls.filter(([path]) => path === '/api/songs/1855/playbacks')).toHaveLength(
    2,
  )

  root.querySelector<HTMLButtonElement>('.desktop-share-action')!.click()
  await nextTick()
  const code = root.querySelector<HTMLTextAreaElement>('textarea[aria-label="歌曲分享码"]')!.value
  expect(new URL(code).searchParams.get('s')).toBe('kuwo')
  expect(new URL(code).searchParams.get('t')).toBe('203164')
})

it('opens a desktop share in the wider Web dialog and keeps a manual play action if autoplay is blocked', async () => {
  app.unmount()
  pinia = createPinia()
  const song = {
    ...track,
    id: 898,
    source: 'kuwo',
    source_track_id: '7095195',
    title: '大鱼',
    artist: '周深',
  } as const
  const requests = vi
    .spyOn(globalThis, 'fetch')
    .mockImplementation(async () => Response.json({ status: 'available', song, message: '' }))
  app = createApp(App, { desktop: true, cloud: true }).use(pinia)
  app.mount(root)
  const player = usePlayer(pinia)
  const start = vi.spyOn(player, 'play').mockImplementation(async () => {
    player.current = song
    player.needsGesture = true
    player.message = '浏览器需要你的确认，点击播放继续'
  })
  const resume = vi.spyOn(player, 'toggle').mockImplementation(async () => {
    player.needsGesture = false
    player.playing = true
  })
  const share = [...root.querySelectorAll<HTMLButtonElement>('aside > button')].find((button) =>
    button.textContent?.includes('打开分享'),
  )!
  share.click()
  await nextTick()
  const dialog = root.querySelector('.share-wide [role="dialog"]')!
  const input = dialog.querySelector('textarea')!
  expect(input.rows).toBe(5)
  input.value = 'tingjian://song?s=kuwo&t=7095195&q=%E5%A4%A7%E9%B1%BC&a=%E5%91%A8%E6%B7%B1'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  dialog
    .querySelector('form')!
    .dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await rendered()

  const [, init] = requests.mock.calls.find(([path]) => path === '/api/desktop/songs/restore')!
  expect(JSON.parse(String(init?.body))).toEqual({
    source: 'kuwo',
    source_track_id: '7095195',
    query_hint: '大鱼',
    metadata_only: true,
  })
  expect(start).toHaveBeenCalledWith(song, [song], undefined, true)
  expect(root.querySelector('.share-wide [role="status"]')?.textContent).toContain('点击播放继续')
  dialog.querySelector<HTMLButtonElement>('.primary')!.click()
  await rendered()
  expect(resume).toHaveBeenCalledOnce()
  expect(root.querySelector('.share-wide')).toBeNull()
})

it('credits DataShare in the page footer and about dialog', async () => {
  await rendered()
  expect(root.querySelector('.page-foot')?.textContent).toContain('作者：DataShare')
  ;(root.querySelector('.side-foot') as HTMLButtonElement).click()
  await nextTick()
  expect(root.querySelector('[role="dialog"]')?.textContent).toContain('作者：DataShare')
})
