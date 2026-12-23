import { http } from '@kit.NetworkKit';
import { Catalog, CLOUD_SOURCES, cloudSourceName, MusicApi, ProviderProgress, sleep, SongData } from './Api';

const PAGE_SIZE: number = 4;

interface KuwoTrack {
  MUSICRID?: string;
  musicrid?: string;
  SONGNAME?: string;
  NAME?: string;
  name?: string;
  ARTIST?: string;
  ALBUM?: string;
  hts_MVPIC?: string;
  albumpic?: string;
  DURATION?: string | number;
}
interface KuwoResponse { abslist?: KuwoTrack[]; TOTAL?: string | number; }

interface Artist { name?: string; }
interface Album { name?: string; picUrl?: string; }
interface NeteaseTrack {
  id: number;
  name: string;
  ar?: Artist[];
  artists?: Artist[];
  al?: Album;
  album?: Album;
  dt?: number;
  duration?: number;
}
interface NeteaseResult { songs?: NeteaseTrack[]; songCount?: number; }
interface NeteaseResponse { code: number; result?: NeteaseResult; }

interface KugouCover { union_cover?: string; }
interface KugouTrack {
  FileHash?: string;
  HQFileHash?: string;
  Hash?: string;
  SongName?: string;
  OriSongName?: string;
  SingerName?: string;
  AlbumName?: string;
  Duration?: string | number;
  ResDuration?: string | number;
  trans_param?: KugouCover;
}
interface KugouResult { lists: KugouTrack[]; }
interface KugouResponse { status: number; data: KugouResult; }

interface SourcePage { name: string; status: string; items: SongData[]; hasMore: boolean; }

export async function searchOnDevice(keyword: string, page: number, api: MusicApi): Promise<Catalog> {
  const cloud = cloudSearch(keyword, page, api);
  const local: SourcePage[] = await Promise.all([
    searchSource('酷我', () => kuwo(keyword, page)),
    searchSource('网易云', () => netease(keyword, page)),
    searchSource('酷狗', () => kugou(keyword, page))
  ]);
  const pages: SourcePage[] = local.concat(await cloud);
  const items: SongData[] = [];
  for (let index = 0; index < PAGE_SIZE; index++) {
    for (const result of pages) {
      const item = result.items[index];
      if (item) items.push(item);
    }
  }
  return {
    items,
    refreshing: false,
    has_more: page < 100 && pages.some((result: SourcePage) => result.hasMore),
    verification_pending: 0,
    search_sources: pages.map((result: SourcePage): ProviderProgress => ({
      name: result.name, status: result.status, count: result.items.length
    })),
    collection_failed: pages.every((result: SourcePage) => result.status === 'error'),
    retry_after: 0
  };
}

async function cloudSearch(keyword: string, page: number, api: MusicApi): Promise<SourcePage[]> {
  const path = '/search?q=' + encodeURIComponent(keyword) + '&page=' + page +
    '&source=' + encodeURIComponent(CLOUD_SOURCES.join(','));
  let result: Catalog | undefined;
  try {
    result = await api.request<Catalog>(path);
    for (let attempt = 0; result.refreshing && attempt < 8; attempt++) {
      await sleep(850);
      result = await api.request<Catalog>(path);
    }
  } catch (_) { }
  const catalog = result;
  return CLOUD_SOURCES.map((source: string): SourcePage => ({
    name: cloudSourceName(source),
    status: catalog?.search_sources.find((item: ProviderProgress) => item.source === source)?.status ?? 'error',
    items: catalog?.items.filter((song: SongData) => song.source === source) ?? [],
    hasMore: catalog?.has_more ?? false
  }));
}

async function searchSource(name: string, find: () => Promise<SongData[]>): Promise<SourcePage> {
  try {
    const songs = await find();
    const seen = new Set<string>();
    const items = songs.slice(0, PAGE_SIZE).filter((song: SongData) => {
      if (!/^[A-Za-z0-9_-]{1,100}$/.test(song.source_track_id) || !song.title || seen.has(song.source_track_id)) {
        return false;
      }
      seen.add(song.source_track_id);
      return true;
    });
    return { name, status: 'ok', items, hasMore: songs.length >= PAGE_SIZE };
  } catch (_) {
    return { name, status: 'error', items: [], hasMore: false };
  }
}

async function kuwo(keyword: string, page: number): Promise<SongData[]> {
  const url = 'https://www.kuwo.cn/search/searchMusicBykeyWord?' +
    'vipver=1&client=kt&ft=music&cluster=0&strategy=2012&encoding=utf8&rformat=json&mobi=1&issubtitle=1' +
    '&show_copyright_off=1&pn=' + (page - 1) + '&rn=' + PAGE_SIZE + '&all=' + encodeURIComponent(keyword);
  const data = await searchRequest<KuwoResponse>(url);
  const rows = data.abslist;
  if (!Array.isArray(rows)) {
    if (Number(data.TOTAL) === 0) return [];
    throw new Error('酷我搜索响应无效');
  }
  return rows.map((row: KuwoTrack) => track('kuwo', (row.MUSICRID || row.musicrid || '').replace(/^MUSIC_/, ''),
    row.SONGNAME || row.NAME || row.name, row.ARTIST, row.ALBUM, row.hts_MVPIC || row.albumpic, Number(row.DURATION)));
}

async function netease(keyword: string, page: number): Promise<SongData[]> {
  const form = 's=' + encodeURIComponent(keyword) + '&type=1&limit=' + PAGE_SIZE + '&offset=' + (page - 1) * PAGE_SIZE;
  const data = await searchRequest<NeteaseResponse>('https://music.163.com/api/cloudsearch/pc', form);
  if (data.code !== 200 || !data.result) throw new Error('网易云搜索响应无效');
  const rows = data.result.songs;
  if (!Array.isArray(rows)) {
    if (data.result.songCount === 0) return [];
    throw new Error('网易云搜索响应无效');
  }
  return rows.map((row: NeteaseTrack) => {
    const artists = row.ar || row.artists || [];
    const names = artists.map((artist: Artist) => artist.name || '').filter((name: string) => !!name);
    const album = row.al || row.album;
    return track('netease', String(row.id ?? ''), row.name, names.join(', '),
      album?.name, album?.picUrl, Number(row.dt ?? row.duration) / 1000);
  });
}

async function kugou(keyword: string, page: number): Promise<SongData[]> {
  const url = 'https://songsearch.kugou.com/song_search_v2?format=json&platform=WebFilter&keyword=' +
    encodeURIComponent(keyword) + '&page=' + page + '&pagesize=' + PAGE_SIZE;
  const data = await searchRequest<KugouResponse>(url);
  if (data.status !== 1 || !Array.isArray(data.data?.lists)) throw new Error('酷狗搜索响应无效');
  return data.data.lists.map((row: KugouTrack) => track('kugou', row.FileHash || row.HQFileHash || row.Hash || '',
    row.SongName || row.OriSongName, row.SingerName, row.AlbumName,
    row.trans_param?.union_cover?.replace('{size}', '300'), Number(row.Duration ?? row.ResDuration)));
}

function track(source: string, id: string, title?: string, artist?: string, album?: string, cover?: string,
  duration: number = 0): SongData {
  return {
    source, source_track_id: id, title: plainText(title), artist: plainText(artist) || '未知歌手',
    album: plainText(album), cover_url: cover?.startsWith('https://') ? cover : '',
    duration: Number.isFinite(duration) && duration > 0 ? duration : 0
  };
}

function plainText(value?: string): string {
  const entities: Record<string, string> = { 'amp': '&', 'lt': '<', 'gt': '>', 'quot': '"', 'apos': "'", '#39': "'" };
  return (value || '').replace(/<\/?em>/gi, '').replace(/&(amp|lt|gt|quot|apos|#39);/g,
    (reference: string, name: string) => entities[name] ?? reference).trim();
}

async function searchRequest<T>(url: string, form?: string): Promise<T> {
  const request = http.createHttp();
  try {
    const headers: Record<string, string> = { 'Accept': 'application/json' };
    if (form) headers['Content-Type'] = 'application/x-www-form-urlencoded';
    const response = await request.request(url, {
      method: form ? http.RequestMethod.POST : http.RequestMethod.GET,
      header: headers, extraData: form, expectDataType: http.HttpDataType.STRING,
      connectTimeout: 7000, readTimeout: 7000
    });
    if (response.responseCode !== 200 || typeof response.result !== 'string') throw new Error('音乐搜索暂不可用');
    return JSON.parse(response.result) as T;
  } finally {
    request.destroy();
  }
}
