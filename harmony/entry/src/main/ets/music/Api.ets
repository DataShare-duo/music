import { http } from '@kit.NetworkKit';
import { asset } from '@kit.AssetStoreKit';
import { util } from '@kit.ArkTS';
import { BusinessError } from '@kit.BasicServicesKit';

export const ORIGIN: string = 'https://music-share.bot.cd';
export const CLOUD_SOURCES: string[] = ['audius', 'fma'];
export const SOURCES: string[] = ['kuwo', 'netease', 'kugou', ...CLOUD_SOURCES];

export function cloudSourceName(source: string): string {
  return source === 'fma' ? 'Free Music Archive' : 'Audius';
}

export interface SongData {
  id?: number;
  source: string;
  source_track_id: string;
  title: string;
  artist: string;
  album: string;
  cover_url: string;
  duration: number;
  play_source_name?: string;
}
export class Song implements SongData {
  id: number;
  source: string;
  source_track_id: string;
  title: string;
  artist: string;
  album: string;
  cover_url: string;
  duration: number;
  play_source_name: string;
  constructor(value: SongData) {
    this.id = value.id ?? 0;
    this.source = value.source;
    this.source_track_id = value.source_track_id;
    this.title = value.title || '未知歌曲';
    this.artist = value.artist || '未知歌手';
    this.album = value.album;
    this.cover_url = value.cover_url.startsWith('https://') ? value.cover_url : '';
    this.duration = value.duration;
    this.play_source_name = value.play_source_name ?? '';
  }
  key(): string { return this.source + ':' + this.source_track_id; }
  sourceName(): string {
    if (this.play_source_name) return this.play_source_name;
    if (this.source === 'kugou') return '酷狗';
    if (this.source === 'netease') return '网易云';
    if (this.source === 'kuwo') return '酷我';
    return CLOUD_SOURCES.includes(this.source) ? cloudSourceName(this.source) : this.source;
  }
  share(): string {
    return ORIGIN + '/song?s=' + encodeURIComponent(this.source) +
      '&t=' + encodeURIComponent(this.source_track_id) +
      '&q=' + encodeURIComponent(this.title.slice(0, 100)) +
      '&a=' + encodeURIComponent(this.artist.slice(0, 200));
  }
}

export interface ProviderProgress { source?: string; name: string; status: string; count: number; }
export interface Catalog {
  items: SongData[];
  refreshing: boolean;
  has_more: boolean;
  verification_pending: number;
  search_sources: ProviderProgress[];
  collection_failed: boolean;
  retry_after: number;
  message?: string;
}
export interface ServiceError { code: string; message: string; }
interface Failure { error?: ServiceError; }
export interface Playback {
  id: string;
  state: string;
  audio_url?: string;
  link_version: number;
  refresh_count: number;
  play_source_name?: string;
  error?: ServiceError;
}
export interface Lyric { time_ms: number; text: string; }
export interface Lyrics { status: string; lines: Lyric[]; plain_text: string; message: string; }
export interface Restore { status: string; song?: SongData; message: string; }
export interface Tokens { email: string; access_token: string; refresh_token: string; recovery_code?: string; }
export interface PendingRegistration { email: string; registration_id: string; }
export interface HistoryItem { key: string; at: number; query?: string; song?: SongData; }
export class History {
  epoch: number = 0;
  items: HistoryItem[] = [];
}
export class Profile {
  active: boolean = false;
  avatar: string = '';
  favorite: HistoryItem[] = [];
  like: HistoryItem[] = [];
  recent: History = new History();
  search: History = new History();
  conflict?: boolean;
}
export interface ProfileEnvelope { data: Profile; }
export interface Identity { email: string; }
export interface Health { status: string; database: string; }

export class LoginInput {
  email: string;
  password: string;
  recovery_code?: string;
  constructor(email: string, password: string, recovery_code?: string) {
    this.email = email;
    this.password = password;
    this.recovery_code = recovery_code;
  }
}
export class VerifyInput {
  email: string;
  registration_id: string;
  code: string;
  constructor(email: string, registration_id: string, code: string) {
    this.email = email;
    this.registration_id = registration_id;
    this.code = code;
  }
}
export class TokenInput {
  refresh_token: string;
  constructor(refresh_token: string) { this.refresh_token = refresh_token; }
}
export class CreatePlayback {
  defer_click: boolean = true;
  client_request_id: string;
  constructor(client_request_id: string) { this.client_request_id = client_request_id; }
}
export class RefreshPlayback {
  expected_version: number;
  constructor(expected_version: number) { this.expected_version = expected_version; }
}
export class RestoreSong {
  source: string;
  source_track_id: string;
  query_hint: string;
  constructor(source: string, source_track_id: string, query_hint: string) {
    this.source = source;
    this.source_track_id = source_track_id;
    this.query_hint = query_hint;
  }
}
export class PersonalInput {
  action: string;
  data: Object;
  constructor(action: string, data: Object) { this.action = action; this.data = data; }
}
export class Mark {
  kind: string;
  song: Song;
  value: boolean;
  opId: string;
  constructor(kind: string, song: Song, value: boolean, opId: string) {
    this.kind = kind;
    this.song = song;
    this.value = value;
    this.opId = opId;
  }
}
export class HistoryOp {
  id: string = util.generateRandomUUID(true);
  at: number = Date.now();
  type: string;
  key?: string;
  query?: string;
  song?: Song;
  sourceName?: string;
  constructor(type: string, key?: string, query?: string, song?: Song, sourceName?: string) {
    this.type = type;
    this.key = key;
    this.query = query;
    this.song = song;
    this.sourceName = sourceName;
  }
}
export class HistoryInput {
  kind: string;
  epoch: number;
  ops: HistoryOp[];
  constructor(kind: string, epoch: number, ops: HistoryOp[]) {
    this.kind = kind;
    this.epoch = epoch;
    this.ops = ops;
  }
}
export class Avatar {
  mime: string;
  base64: string;
  constructor(mime: string, base64: string) { this.mime = mime; this.base64 = base64; }
}
export class Empty {}

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}
export function asError(error: Object): Error {
  return error instanceof Error ? error : new Error('连接失败，请稍后重试');
}
export function describe(error: Object): string {
  return error instanceof ApiError ? error.message : '连接失败，请稍后重试';
}
export function sleep(ms: number): Promise<void> {
  return new Promise<void>((resolve) => setTimeout(resolve, ms));
}

export class MusicApi {
  async request<T>(path: string, data?: Object, token?: string): Promise<T> {
    const request = http.createHttp();
    const endpoint = ORIGIN + (path.startsWith('/api/') ? '' : '/api/mobile/v1') + path;
    const headers: Record<string, string> = { 'Accept': 'application/json', 'Content-Type': 'application/json' };
    if (token) headers['Authorization'] = 'Bearer ' + token;
    try {
      const response = await request.request(endpoint, {
        method: data ? http.RequestMethod.POST : http.RequestMethod.GET,
        header: headers, extraData: data ? JSON.stringify(data) : undefined,
        connectTimeout: 10000, readTimeout: path.startsWith('/songs/') && path.endsWith('/playbacks') ? 40000 : 20000,
        expectDataType: http.HttpDataType.STRING
      });
      const body = typeof response.result === 'string' ? response.result : '{}';
      if (response.responseCode < 200 || response.responseCode > 299) {
        let message = '服务暂时不可用';
        let code = 'request_failed';
        try {
          const result = JSON.parse(body) as Failure;
          message = result.error?.message ?? message;
          code = result.error?.code ?? code;
        } catch (_) { }
        throw new ApiError(response.responseCode, code, message);
      }
      return JSON.parse(body) as T;
    } finally {
      request.destroy();
    }
  }
}

export class TokenStore {
  private readonly notFound: number = 24000002;
  private alias: Uint8Array = new util.TextEncoder().encodeInto('com.datashare.music.session');

  async load(): Promise<Tokens | undefined> {
    const query: asset.AssetMap = new Map();
    query.set(asset.Tag.ALIAS, this.alias);
    query.set(asset.Tag.RETURN_TYPE, asset.ReturnType.ALL);
    try {
      const rows = await asset.query(query);
      const value = rows[0]?.get(asset.Tag.SECRET);
      if (value instanceof Uint8Array) {
        return JSON.parse(util.TextDecoder.create('utf-8').decodeToString(value)) as Tokens;
      }
    } catch (error) {
      if ((error as BusinessError).code !== this.notFound) {
        throw new ApiError(503, 'credential_store', '暂时无法读取本机登录，请稍后重试');
      }
    }
    return undefined;
  }

  async save(tokens?: Tokens): Promise<void> {
    const query: asset.AssetMap = new Map();
    query.set(asset.Tag.ALIAS, this.alias);
    if (!tokens) {
      try { await asset.remove(query); }
      catch (error) {
        if ((error as BusinessError).code !== this.notFound) {
          throw new ApiError(503, 'credential_store', '无法清除本机登录，请检查设备存储');
        }
      }
      return;
    }
    const saved: Tokens = { email: tokens.email, access_token: tokens.access_token, refresh_token: tokens.refresh_token };
    const data: asset.AssetMap = new Map();
    data.set(asset.Tag.SECRET, new util.TextEncoder().encodeInto(JSON.stringify(saved)));
    try { await asset.update(query, data); }
    catch (error) {
      if ((error as BusinessError).code !== this.notFound) {
        throw new ApiError(503, 'credential_store', '无法保存本机登录，请检查设备存储');
      }
      data.set(asset.Tag.ALIAS, this.alias);
      try { await asset.add(data); }
      catch (_) { throw new ApiError(503, 'credential_store', '无法保存本机登录，请检查设备存储'); }
    }
  }
}
