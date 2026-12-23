const site = 'https://music-share.bot.cd'
const pageSize = 4

async function metadata(url, form) {
  try {
    const response = await fetch(url, {
      method: form ? 'POST' : 'GET',
      body: form,
      credentials: 'omit',
      redirect: 'error',
      signal: AbortSignal.timeout(8000),
    })
    return response.ok ? await response.json() : null
  } catch {
    return null
  }
}

async function search(keyword, page) {
  const kuwoQuery = new URLSearchParams({
    vipver: '1', client: 'kt', ft: 'music', cluster: '0', strategy: '2012', encoding: 'utf8',
    rformat: 'json', mobi: '1', issubtitle: '1', show_copyright_off: '1',
    pn: String(page - 1), rn: String(pageSize), all: keyword,
  })
  const neteaseForm = new URLSearchParams({
    s: keyword, type: '1', limit: String(pageSize), offset: String((page - 1) * pageSize),
  })
  const kugouQuery = new URLSearchParams({
    format: 'json', platform: 'WebFilter', keyword, page: String(page), pagesize: String(pageSize),
  })
  const [kuwo, netease, kugou] = await Promise.all([
    metadata('https://www.kuwo.cn/search/searchMusicBykeyWord?' + kuwoQuery),
    metadata('https://music.163.com/api/cloudsearch/pc', neteaseForm),
    metadata('https://songsearch.kugou.com/song_search_v2?' + kugouQuery),
  ])
  return { kuwo, netease, kugou }
}

chrome.runtime.onMessageExternal.addListener((message, sender, reply) => {
  if (sender.origin !== site || message?.type !== 'tingjian-search-v1') return false
  const keyword = typeof message.keyword === 'string' ? message.keyword.trim() : ''
  const page = message.page
  if (!keyword || keyword.length > 100 || !Number.isInteger(page) || page < 1 || page > 100) return false
  void search(keyword, page).then((providers) => reply({ providers }))
  return true
})
