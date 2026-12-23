const input = new URLSearchParams(location.hash.slice(1))
const keyword = input.get('q') || ''
const page = Number(input.get('page'))
if (window.origin === 'null' && window.parent !== window &&
    keyword && keyword.length <= 100 && Number.isInteger(page) && page >= 1 && page <= 100) {
  const send = (payload) => parent.postMessage({ type: 'tingjian-kugou-v1', payload }, location.origin)
  window.tingjianKugouResults = send
  const params = new URLSearchParams({
    format: 'json',
    callback: 'tingjianKugouResults',
    keyword,
    platform: 'WebFilter',
    page: String(page),
    pagesize: '4',
  })
  const script = document.createElement('script')
  script.src = 'https://songsearch.kugou.com/song_search_v2?' + params
  script.onerror = () => send(null)
  document.head.append(script)
}
