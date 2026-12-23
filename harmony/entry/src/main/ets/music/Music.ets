import { common, wantAgent } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { avSession } from '@kit.AVSessionKit';
import { backgroundTaskManager } from '@kit.BackgroundTasksKit';
import { media } from '@kit.MediaKit';
import {
  ApiError, Avatar, Catalog, CreatePlayback, Empty, Health, HistoryInput, HistoryOp,
  Identity, LoginInput, Lyric, Lyrics, Mark, MusicApi, PendingRegistration, PersonalInput,
  Playback, Profile, ProfileEnvelope, RefreshPlayback, Restore, RestoreSong, Song, SongData,
  TokenInput, Tokens, TokenStore, VerifyInput, SOURCES, asError, describe, sleep
} from './Api';
import { searchOnDevice } from './DirectSearch';

@Observed
export class MusicView {
  current?: Song;
  queue: Song[] = [];
  shared?: Song;
  linkRevision: number = 0;
  foreground: boolean = true;
  loading: boolean = false;
  playing: boolean = false;
  position: number = 0;
  duration: number = 0;
  message: string = '';
  lyricMessage: string = '';
  lyrics: Lyric[] = [];
  events: string[] = [];
  email: string = '';
  pending?: PendingRegistration;
  recovery: string = '';
  profile: Profile = new Profile();
  avatar: string = '';
}

class Music {
  view: MusicView = new MusicView();
  api: MusicApi = new MusicApi();
  recommendations: Song[] = [];
  private context?: common.UIAbilityContext;
  private player?: media.AVPlayer;
  private session?: avSession.AVSession;
  private playback?: Playback;
  private started: string = '';
  private generation: number = 0;
  private wanted: boolean = false;
  private background: boolean = false;
  private backgroundRequest?: Promise<void>;
  private tokens?: Tokens;
  private credentialsLoaded: boolean = false;
  private authWork: Promise<void> = Promise.resolve();
  private credentials: TokenStore = new TokenStore();

  initialize(context: common.UIAbilityContext): void {
    this.context = context;
  }

  private serial<T>(work: () => Promise<T>): Promise<T> {
    const result = this.authWork.then(work);
    this.authWork = result.then(() => {}, () => {});
    return result;
  }

  private log(event: string): void {
    this.view.events = [event, ...this.view.events].slice(0, 40);
  }

  receive(link: string): void {
    if (link === 'tingjian://home') {
      this.view.shared = undefined;
      this.view.linkRevision++;
      return;
    }
    if (!link.startsWith('tingjian://song?') && !link.startsWith('https://music-share.bot.cd/song?')) return;
    try {
      const params: Map<string, string> = new Map();
      link.split('?')[1].split('&').forEach((part: string) => {
        const offset = part.indexOf('=');
        if (offset > 0) params.set(part.slice(0, offset),
          decodeURIComponent(part.slice(offset + 1).replace(/\+/g, ' ')));
      });
      const source = params.get('s') ?? '';
      const track = params.get('t') ?? '';
      if (!SOURCES.includes(source) || !/^[A-Za-z0-9_-]{1,100}$/.test(track)) return;
      const value: SongData = {
        source: source, source_track_id: track, title: (params.get('q') ?? '分享歌曲').slice(0, 100),
        artist: (params.get('a') ?? '未知歌手').slice(0, 200), album: '', cover_url: '', duration: 0
      };
      this.view.shared = new Song(value);
      this.view.linkRevision++;
    } catch (_) { }
  }

  async catalog(query: string, page: number): Promise<Catalog> {
    return query ? searchOnDevice(query, page, this.api) : this.api.request<Catalog>('/home?refill=true');
  }

  private async mediaSession(): Promise<avSession.AVSession> {
    const context = this.context;
    if (!context) throw new Error('应用正在初始化');
    if (this.session) return this.session;
    const session = await avSession.createAVSession(context, '听见音乐', 'audio');
    session.on('play', () => { if (!this.view.playing) void this.toggle(); });
    session.on('pause', () => { void this.pause(); });
    session.on('stop', () => { void this.pause(); });
    session.on('playNext', () => { void this.step(1); });
    session.on('playPrevious', () => { void this.step(-1); });
    session.on('seek', (position: number) => this.seek(position));
    await session.activate();
    this.session = session;
    return session;
  }

  private async startBackground(): Promise<void> {
    const context = this.context;
    if (!context || this.background) return;
    if (this.backgroundRequest) return this.backgroundRequest;
    const task = async (): Promise<void> => {
      const agent = await wantAgent.getWantAgent({
        wants: [{ bundleName: 'com.datashare.music', abilityName: 'EntryAbility' }],
        operationType: wantAgent.OperationType.START_ABILITY,
        requestCode: 0,
        wantAgentFlags: [wantAgent.WantAgentFlags.UPDATE_PRESENT_FLAG]
      });
      await backgroundTaskManager.startBackgroundRunning(context, backgroundTaskManager.BackgroundMode.AUDIO_PLAYBACK, agent);
      this.background = true;
    };
    this.backgroundRequest = task();
    try { await this.backgroundRequest; }
    finally { this.backgroundRequest = undefined; }
  }

  private async stopBackground(): Promise<void> {
    const context = this.context;
    if (!context || !this.background || this.wanted) return;
    this.background = false;
    try { await backgroundTaskManager.stopBackgroundRunning(context); }
    catch (_) { }
  }

  private updateSession(playing: boolean): void {
    const state: avSession.AVPlaybackState = {
      state: playing ? avSession.PlaybackState.PLAYBACK_STATE_PLAY : avSession.PlaybackState.PLAYBACK_STATE_PAUSE,
      position: { elapsedTime: this.view.position, updateTime: Date.now() },
      speed: playing ? 1 : 0
    };
    void this.session?.setAVPlaybackState(state).catch(() => {});
  }

  private async releasePlayer(): Promise<void> {
    const old = this.player;
    this.player = undefined;
    if (old) {
      try { await old.release(); } catch (_) { }
    }
  }

  async play(song: Song, queue: Song[], force: boolean = false): Promise<void> {
    if (!SOURCES.includes(song.source)) {
      this.view.message = '该歌曲的来源已停用';
      return;
    }
    if (!force && this.view.current?.key() === song.key() && (this.view.playing || this.view.loading)) return;
    const ticket = ++this.generation;
    this.wanted = true;
    this.view.loading = true;
    this.view.queue = queue.some((item: Song) => item.key() === song.key()) ? queue : [...queue, song];
    try {
      await this.mediaSession();
      try { await this.startBackground(); } catch (_) { }
      if (ticket === this.generation) await this.prepare(song, ticket);
    } catch (error) {
      if (ticket === this.generation) this.fail(describe(error as Object));
    }
  }

  async pause(): Promise<void> {
    this.wanted = false;
    if (this.view.loading) {
      this.generation++;
      this.view.loading = false;
      this.view.message = '已暂停';
      await this.releasePlayer();
    } else if (this.player?.state === 'playing') {
      await this.player.pause().catch(() => {});
    }
    await this.stopBackground();
  }

  async toggle(): Promise<void> {
    if (this.view.playing || this.view.loading) { await this.pause(); return; }
    const song = this.view.current;
    if (!song) return;
    if (this.player?.state === 'paused' || this.player?.state === 'prepared') {
      this.wanted = true;
      try { await this.startBackground(); } catch (_) { }
      await this.player.play().catch(() => this.fail('播放失败，请重试'));
    } else {
      await this.play(song, this.view.queue, true);
    }
  }

  async step(direction: number): Promise<void> {
    const queue = this.view.queue;
    if (queue.length < 2) { this.view.message = '此刻歌单只有一首歌'; return; }
    const index = Math.max(0, queue.findIndex((item: Song) => item.key() === this.view.current?.key()));
    await this.play(queue[(index + direction + queue.length) % queue.length], queue);
  }

  seek(position: number): void {
    if (!this.view.loading && ['prepared', 'playing', 'paused', 'completed'].includes(this.player?.state ?? '')) {
      this.player?.seek(Math.max(0, Math.min(position, this.view.duration)), media.SeekMode.SEEK_PREV_SYNC);
    }
  }

  private async restore(song: Song, ticket: number): Promise<Song> {
    if (song.id > 0) return song;
    for (let attempt = 0; attempt < 7 && ticket === this.generation; attempt++) {
      const restored = await this.api.request<Restore>('/songs/restore',
        new RestoreSong(song.source, song.source_track_id, song.title.slice(0, 100)));
      if (restored.status === 'available' && restored.song) return new Song(restored.song);
      if (restored.status !== 'pending') throw new ApiError(404, 'restore_failed', restored.message || '歌曲暂不可用');
      await sleep(2000);
    }
    throw new ApiError(408, 'restore_timeout', '歌曲恢复超时');
  }

  private async waitForAudio(initial: Playback, ticket: number): Promise<Playback> {
    let result = initial;
    for (let index = 0; index < 22 && ticket === this.generation; index++) {
      if (['ready', 'playing'].includes(result.state) && result.audio_url?.startsWith('https://')) return result;
      if (result.error || ['expired', 'failed', 'unavailable'].includes(result.state)) {
        throw new ApiError(422, result.error?.code ?? 'source_unavailable', result.error?.message ?? '直连音源暂不可用');
      }
      await sleep(1350);
      if (ticket === this.generation) result = await this.api.request<Playback>('/playbacks/' + initial.id);
    }
    throw new ApiError(408, 'audio_timeout', '解析音源超时，请重试');
  }

  private async prepare(song: Song, ticket: number): Promise<void> {
    this.view.current = song;
    this.view.playing = false;
    this.view.position = 0;
    this.view.duration = song.duration * 1000;
    this.view.lyrics = [];
    this.view.lyricMessage = '正在获取歌词';
    this.view.message = '正在验证完整音源';
    this.playback = undefined;
    this.started = '';
    await this.releasePlayer();
    const resolved = await this.restore(song, ticket);
    if (ticket !== this.generation || !this.wanted) return;
    const created = await this.api.request<Playback>('/songs/' + resolved.id + '/playbacks',
      new CreatePlayback(util.generateRandomUUID(true)));
    const ready = await this.waitForAudio(created, ticket);
    if (ticket !== this.generation || !this.wanted) return;
    await this.install(resolved, ready, 0, ticket);
    void this.loadLyrics(ready.id, ticket);
  }

  private async loadLyrics(id: string, ticket: number): Promise<void> {
    try {
      const value = await this.api.request<Lyrics>('/playbacks/' + id + '/lyrics');
      if (ticket !== this.generation) return;
      this.view.lyrics = value.status === 'plain' ? value.plain_text.split('\n').map((text: string): Lyric => {
        return { time_ms: -1, text: text };
      }) : value.lines;
      this.view.lyricMessage = value.message || '暂无歌词';
    } catch (_) {
      if (ticket === this.generation) this.view.lyricMessage = '歌词暂不可用';
    }
  }

  private async install(song: Song, playback: Playback, position: number, ticket: number): Promise<void> {
    await this.releasePlayer();
    const player = await media.createAVPlayer();
    if (ticket !== this.generation || !this.wanted) { await player.release(); return; }
    this.player = player;
    this.playback = playback;
    song.play_source_name = playback.play_source_name ?? song.play_source_name;
    this.view.current = song;
    const metadata: avSession.AVMetadata = {
      assetId: playback.id, title: song.title, artist: song.artist, duration: this.view.duration
    };
    await this.session?.setAVMetadata(metadata).catch(() => {});
    if (ticket !== this.generation || player !== this.player) return;
    player.on('timeUpdate', (time: number) => {
      if (player !== this.player) return;
      this.view.position = time;
      this.updateSession(this.view.playing);
    });
    player.on('durationUpdate', (duration: number) => {
      if (player === this.player) this.view.duration = duration;
    });
    player.on('stateChange', (state: media.AVPlayerState) => {
      if (player !== this.player || ticket !== this.generation) return;
      if (state === 'initialized') void player.prepare().catch(() => { void this.onError(ticket); });
      if (state === 'prepared') {
        this.view.loading = false;
        this.view.message = '';
        if (position > 0) this.seek(position);
        if (this.wanted) void player.play().catch(() => { void this.onError(ticket); });
      }
      if (state === 'playing' || state === 'paused' || state === 'completed' || state === 'stopped') {
        this.view.playing = state === 'playing';
        this.updateSession(this.view.playing);
      }
      if (state === 'playing') this.acknowledge(song, playback.id);
      if (state === 'completed' && this.wanted && !this.view.loading) void this.continueDiscovery(ticket);
    });
    player.on('error', () => { void this.onError(ticket); });
    player.url = playback.audio_url ?? '';
  }

  private acknowledge(song: Song, id: string): void {
    if (this.started === id) return;
    this.started = id;
    this.log('开始播放 · ' + song.title + ' · ' + song.sourceName());
    void this.acknowledgeRemote(id);
    void this.record('recent', new HistoryOp('put', undefined, undefined, song, song.sourceName())).catch(() => {});
  }

  private async acknowledgeRemote(id: string): Promise<void> {
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        await this.api.request<Object>('/playbacks/' + id + '/started', new Empty());
        return;
      } catch (_) { if (attempt < 2) await sleep(2000); }
    }
  }

  private async onError(ticket: number): Promise<void> {
    const playback = this.playback;
    const song = this.view.current;
    if (!playback || !song || !this.wanted || ticket !== this.generation) return;
    if (playback.refresh_count > 0) { this.fail('音源连接失败，请重新播放'); return; }
    const position = this.view.position;
    const next = ++this.generation;
    this.view.loading = true;
    this.view.message = '正在刷新当前音源';
    try {
      const result = await this.api.request<Playback>('/playbacks/' + playback.id + '/refresh',
        new RefreshPlayback(playback.link_version));
      const ready = await this.waitForAudio(result, next);
      if (next === this.generation) await this.install(song, ready, position, next);
    } catch (error) {
      if (next === this.generation) this.fail(describe(error as Object));
    }
  }

  private async continueDiscovery(ticket: number): Promise<void> {
    this.view.loading = true;
    this.view.message = '正在获取推荐歌曲';
    this.log('播放结束 · 正在从首页推荐续播');
    const last = this.view.current?.key();
    const skipped = new Set<string>();
    try {
      while (this.wanted && ticket === this.generation) {
        const result = await this.catalog('', 1);
        if (result.collection_failed) { this.fail('暂时无法获取推荐，请手动重试'); return; }
        const pool = result.items.length ? result.items.map((item: SongData) => new Song(item)) : this.recommendations;
        const choices = pool.filter((item: Song) => item.key() !== last && !skipped.has(item.key()));
        if (choices.length) {
          const song = choices[Math.floor(Math.random() * choices.length)];
          this.view.queue = pool;
          try {
            await this.prepare(song, ticket);
            return;
          } catch (error) {
            if (!(error instanceof ApiError) || error.status !== 422) throw asError(error as Object);
            skipped.add(song.key());
          }
        } else {
          skipped.clear();
          await sleep(Math.max(3, Math.min(result.retry_after || 4, 60)) * 1000);
        }
      }
    } catch (error) {
      if (ticket === this.generation) this.fail(describe(error as Object));
    }
  }

  private fail(message: string): void {
    this.wanted = false;
    this.view.loading = false;
    this.view.message = message;
    this.log(message);
    void this.stopBackground();
  }

  async close(): Promise<void> {
    this.wanted = false;
    this.generation++;
    await this.stopBackground();
    await this.releasePlayer();
    await this.session?.destroy();
    this.session = undefined;
    this.view.playing = false;
  }

  private async saveSession(value: Tokens): Promise<void> {
    await this.credentials.save(value);
    this.tokens = value;
    this.credentialsLoaded = true;
    this.view.email = value.email;
  }

  private async clearAccount(): Promise<void> {
    await this.credentials.save();
    this.tokens = undefined;
    this.credentialsLoaded = true;
    this.view.email = '';
    this.view.avatar = '';
    this.view.profile = new Profile();
    this.view.recovery = '';
  }

  private async authorized<T>(path: string, body?: Object): Promise<T> {
    const tokens = this.tokens;
    if (!tokens) throw new ApiError(401, 'signed_out', '请登录个人空间');
    try {
      return await this.api.request<T>(path, body, tokens.access_token);
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== 'invalid_session') throw asError(error as Object);
      try {
        const next = await this.api.request<Tokens>('/auth/resume', new TokenInput(tokens.refresh_token));
        await this.saveSession(next);
        return await this.api.request<T>(path, body, next.access_token);
      } catch (refreshError) {
        if (refreshError instanceof ApiError && refreshError.code === 'invalid_session') await this.clearAccount();
        throw asError(refreshError as Object);
      }
    }
  }

  async register(email: string, password: string): Promise<void> {
    this.view.pending = await this.api.request<PendingRegistration>('/auth/register', new LoginInput(email, password));
  }

  verify(code: string): Promise<void> {
    return this.serial(async () => {
      const form = this.view.pending;
      if (!form) return;
      const result = await this.api.request<Tokens>('/auth/verify', new VerifyInput(form.email, form.registration_id, code));
      await this.saveSession(result);
      this.view.pending = undefined;
      this.view.recovery = result.recovery_code ?? '';
      await this.loadProfileInternal();
    });
  }

  login(email: string, password: string, recovery?: string): Promise<void> {
    return this.serial(async () => {
      const path = recovery ? '/auth/recover' : '/auth/login';
      const result = await this.api.request<Tokens>(path, new LoginInput(email, password, recovery));
      await this.saveSession(result);
      this.view.recovery = result.recovery_code ?? '';
      await this.loadProfileInternal();
    });
  }

  logout(): Promise<void> {
    return this.serial(async () => {
      const tokens = this.tokens;
      await this.clearAccount();
      if (tokens) {
        try { await this.api.request<Object>('/auth/revoke', new TokenInput(tokens.refresh_token)); }
        catch (_) { throw new ApiError(503, 'revoke_failed', '已退出本机，云端暂时无法撤销本次会话'); }
      }
    });
  }

  health(): Promise<Health> { return this.api.request<Health>('/api/health'); }
  identity(): Promise<Identity> { return this.serial(() => this.authorized<Identity>('/auth/me')); }

  private async personal(action: string, data: Object = new Empty()): Promise<Profile> {
    const result = await this.authorized<ProfileEnvelope>('/personal', new PersonalInput(action, data));
    this.view.profile = result.data;
    return result.data;
  }

  private async loadProfileInternal(): Promise<void> {
    if (!this.credentialsLoaded) {
      this.tokens = await this.credentials.load();
      this.credentialsLoaded = true;
      this.view.email = this.tokens?.email ?? '';
    }
    if (this.tokens) this.view.avatar = (await this.personal('avatar.get')).avatar;
  }

  loadProfile(): Promise<void> { return this.serial(() => this.loadProfileInternal()); }

  avatar(mime: string, data: string): Promise<void> {
    return this.serial(async () => {
      await this.personal('avatar.set', new Avatar(mime, data));
      this.view.avatar = 'data:' + mime + ';base64,' + data;
    });
  }

  marked(kind: string, song: Song): boolean {
    const list = kind === 'favorite' ? this.view.profile.favorite : this.view.profile.like;
    return list.some((item) => item.key === song.key());
  }

  mark(kind: string, song: Song, value: boolean): Promise<void> {
    return this.serial(async () => {
      await this.personal('mark.set', new Mark(kind, song, value, util.generateRandomUUID(true)));
    });
  }

  record(kind: string, operation: HistoryOp): Promise<void> {
    return this.serial(async () => {
      if (!this.tokens) return;
      const state = kind === 'search' ? this.view.profile.search : this.view.profile.recent;
      const result = await this.personal('history.sync', new HistoryInput(kind, state.epoch, [operation]));
      if (result.conflict && operation.type !== 'put') throw new ApiError(409, 'history_conflict', '历史已更新，请重试');
    });
  }
}

export const music: Music = new Music();
