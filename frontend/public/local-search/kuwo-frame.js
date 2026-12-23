const input = new URLSearchParams(location.hash.slice(1))
const keyword = input.get('q') || ''
const page = Number(input.get('page'))
if (
  window.origin === 'null' &&
  window.parent !== window &&
  keyword &&
  keyword.length <= 100 &&
  Number.isInteger(page) &&
  page >= 1 &&
  page <= 100
) {
  const send = (payload) =>
    parent.postMessage({ type: 'tingjian-kuwo-v1', payload }, location.origin)
  // Kuwo lowercases the callback name and passes its jsondata object to it.
  const script = document.createElement('script')
  window.tingjiankuworesults = (payload) => {
    script.onload = null
    send(payload)
  }
  const params = new URLSearchParams({
    vipver: '1',
    client: 'kt',
    ft: 'music',
    cluster: '0',
    strategy: '2012',
    encoding: 'utf8',
    rformat: 'json',
    mobi: '1',
    issubtitle: '1',
    show_copyright_off: '1',
    pn: String(page - 1),
    rn: '4',
    all: keyword,
    callback: 'tingjiankuworesults',
  })
  script.src = 'https://www.kuwo.cn/search/searchMusicBykeyWord?' + params
  script.onerror = () => send(null)
  script.onload = () => send(null)
  document.head.append(script)
}
