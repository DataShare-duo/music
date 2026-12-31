import { App } from '@modelcontextprotocol/ext-apps'

type Track = {
  title: string
  artist: string
  source: string
  source_track_id: string
  source_name: string
  web_url: string
  playback: 'available' | 'catalog' | 'unavailable'
  downloadable?: boolean
}

const audio = document.querySelector<HTMLAudioElement>('#audio')!
const list = document.querySelector<HTMLUListElement>('#tracks')!
const status = document.querySelector<HTMLParagraphElement>('#status')!
const app = new App({ name: 'tingjian-player', version: '1.1.0' })

let playlist: { track: Track; web: URL }[] = []
let current = -1

function text<K extends keyof HTMLElementTagNameMap>(tag: K, value: string) {
  const element = document.createElement(tag)
  element.textContent = value
  return element
}

function mediaUrl(track: Track, web: URL) {
  return new URL(`/mcp-media/${track.source}/${track.source_track_id}`, web.origin)
}

function markCurrent() {
  list.querySelectorAll('li').forEach((row, index) => {
    row.classList.toggle('playing', index === current)
  })
}

async function playAt(index: number) {
  if (index < 0 || index >= playlist.length) {
    current = -1
    markCurrent()
    status.textContent = playlist.length ? '歌单已播放完毕' : '暂无可播放歌曲'
    return
  }
  const entry = playlist[index]
  current = index
  markCurrent()
  audio.hidden = false
  const media = mediaUrl(entry.track, entry.web)
  if (audio.src !== media.href) audio.src = media.href
  audio.setAttribute('aria-label', `播放 ${entry.track.title}`)
  status.textContent = entry.track.title
  try {
    await audio.play()
  } catch (error) {
    if (!(error instanceof DOMException && error.name === 'AbortError')) {
      status.textContent = '当前无法起播，可以在听见中打开'
    }
  }
}

function openLink(label: string, url: URL, onClick?: () => void) {
  const link = text('a', label)
  link.href = url.href
  link.target = '_blank'
  link.rel = 'noopener noreferrer'
  link.addEventListener('click', (event) => {
    onClick?.()
    if (!app.getHostCapabilities()?.openLinks) return
    event.preventDefault()
    const reportError = () => (status.textContent = '可以复制该链接到浏览器打开')
    void app.openLink({ url: url.href }).then((result) => {
      if (result.isError) reportError()
    }, reportError)
  })
  return link
}

function render(tracks: Track[], message: string) {
  audio.pause()
  if (audio.hasAttribute('src')) {
    audio.removeAttribute('src')
    audio.load()
  }
  audio.hidden = true
  current = -1
  playlist = []
  list.replaceChildren()
  for (const track of tracks) {
    if (
      track.playback !== 'available' ||
      !/^[a-z]+$/.test(track.source) ||
      !/^[A-Za-z0-9_-]{1,100}$/.test(track.source_track_id)
    )
      continue
    let web: URL
    try {
      web = new URL(track.web_url)
    } catch {
      continue
    }
    if (!['https:', 'http:'].includes(web.protocol)) continue
    if (web.pathname === '/listen') {
      web.pathname = '/'
      web.searchParams.set('play', '1')
    }
    if (
      web.pathname !== '/' ||
      web.searchParams.get('play') !== '1' ||
      web.searchParams.get('s') !== track.source ||
      web.searchParams.get('t') !== track.source_track_id
    )
      continue

    const index = playlist.length
    playlist.push({ track, web })

    const row = document.createElement('li')
    const label = document.createElement('div')
    label.className = 'track'
    label.append(
      text('strong', track.title),
      text('small', `${track.artist} · ${track.source_name}`),
    )
    const actions = document.createElement('div')
    actions.className = 'actions'
    const button = text('button', '播放')
    button.type = 'button'
    button.setAttribute('aria-label', `播放 ${track.title}`)
    button.addEventListener('click', () => void playAt(index))
    actions.append(button)
    actions.append(openLink('在听见中打开', web, () => audio.pause()))
    if (track.downloadable) {
      const file = new URL(
        `/api/song-downloads/${track.source}/${track.source_track_id}`,
        web.origin,
      )
      actions.append(openLink('下载', file))
    }
    row.append(label, actions)
    list.append(row)
  }
  markCurrent()
  status.textContent =
    message || (list.children.length ? `${list.children.length} 首歌曲` : '暂无可播放歌曲')
}

app.ontoolresult = ({ structuredContent }) => {
  const result = structuredContent as
    { items?: Track[]; message?: string; follow_up?: object | null } | undefined
  if (result?.follow_up) {
    render([], '正在补充推荐歌曲…')
    return
  }
  render(result?.items || [], result?.message || '')
}
app.ontoolcancelled = () => {
  status.textContent = '已取消加载歌曲'
}
audio.addEventListener('error', () => {
  if (audio.hasAttribute('src')) status.textContent = '当前无法起播，可以在听见中打开'
})
audio.addEventListener('ended', () => {
  void playAt(current + 1)
})
void app.connect().catch(() => {
  status.textContent = '播放器暂不可用，可以使用听见网页链接'
})
