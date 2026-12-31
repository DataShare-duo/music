import { common } from '@kit.AbilityKit';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { util } from '@kit.ArkTS';
import { pasteboard } from '@kit.BasicServicesKit';
import { fileIo, picker } from '@kit.CoreFileKit';
import { systemShare } from '@kit.ShareKit';
import { promptAction } from '@kit.ArkUI';
import { Catalog, HistoryItem, HistoryOp, Lyric, ORIGIN, ProviderProgress, Song, SongData, describe } from '../music/Api';
import { Recording, downloadableSongs, saveSong } from '../music/Download';
import { MusicView, music } from '../music/Music';

const PAPER: string = '#F8F9FA';
const PINE: string = '#28624E';
const INK: string = '#2C3430';
const SAGE: string = '#EDF4EF';
const MUTED: string = '#56675D';
const LINE: string = '#E1E8DF';
const SURFACE: string = '#FFFFFF';
const MOODS: string[][] = [['华语流行', '抖音热歌', '民谣'], ['治愈', '轻音乐', '经典华语']];

@Entry
@Component
struct Index {
  @State @Watch('observePlayer') view: MusicView = music.view;
  @State private screen: string = 'home';
  @State private beforePlayer: string = 'home';
  @State private songs: Song[] = [];
  @State private result: Catalog | undefined = undefined;
  @State private query: string = '';
  @State private searched: string = '';
  @State private page: number = 1;
  @State private waiting: boolean = false;
  @State private notice: string = '';
  @State private showLyrics: boolean = false;
  @State private showQueue: boolean = false;
  @State private drag: number = 0;
  @State private tab: string = 'recent';
  @State private personalPage: number = 0;
  @State private authMode: string = 'login';
  @State private email: string = '';
  @State private password: string = '';
  @State private code: string = '';
  @State private recovery: string = '';
  @State private busy: boolean = false;
  @State private health: string = '待检查';
  @State private downloading: boolean = false;
  @State private recordings: Recording[] = [];
  @State private recordingPage: number = 1;
  @State private moreRecordings: boolean = false;
  @State private loadingRecordings: boolean = false;
  @State private recordingError: boolean = false;
  private polling: number = -1;
  private generation: number = 0;
  private revision: number = -1;
  private previousForeground: boolean = true;
  private lyricIndex: number = -1;
  private nextFollow: number = 0;
  private swipeStarted: number = 0;
  private lyricScroller: Scroller = new Scroller();

  aboutToAppear(): void { this.observePlayer(); this.load(false); void this.loadRecordings(1); }
  aboutToDisappear(): void { this.stopPoll(); }

  onBackPress(): boolean {
    if (this.showQueue) { this.showQueue = false; return true; }
    if (this.screen === 'player') { this.navigate(this.beforePlayer); return true; }
    if (this.screen !== 'home') { this.navigate('home'); return true; }
    return false;
  }

  private observePlayer(): void {
    if (this.view.linkRevision !== this.revision) {
      this.revision = this.view.linkRevision;
      if (this.view.shared) this.navigate('share');
    }
    if (this.previousForeground !== this.view.foreground) {
      this.previousForeground = this.view.foreground;
      if (!this.view.foreground) this.stopPoll();
      else this.load(true);
    }
    const index = this.currentLyric();
    if (this.showLyrics && index >= 0 && index !== this.lyricIndex && Date.now() > this.nextFollow) {
      this.lyricScroller.scrollToIndex(Math.max(0, index - 2), true);
    }
    this.lyricIndex = index;
  }

  private currentLyric(): number {
    let index = -1;
    this.view.lyrics.forEach((line: Lyric, i: number) => {
      if (line.time_ms >= 0 && line.time_ms <= this.view.position) index = i;
    });
    return index;
  }

  private stopPoll(): void {
    clearTimeout(this.polling);
    this.generation++;
  }

  private navigate(screen: string): void {
    this.stopPoll();
    this.screen = screen;
    this.notice = '';
    this.waiting = false;
    if (screen === 'player') return;
    if (screen === 'mine') { void this.attempt(() => music.loadProfile()); return; }
    if (screen === 'home' || screen === 'search') {
      this.songs = [];
      this.result = undefined;
      this.load(false);
    }
  }

  private load(poll: boolean, shuffle: boolean = false): void {
    if (!this.view.foreground || (this.screen !== 'home' && this.screen !== 'search')) return;
    const query = this.screen === 'search' ? this.searched : '';
    if (this.screen === 'search' && !query) return;
    this.stopPoll();
    const ticket = this.generation;
    this.waiting = !poll;
    void music.catalog(query, this.page).then((value: Catalog) => {
      if (ticket !== this.generation) return;
      this.result = value;
      const songs = value.items.map((song: SongData) => new Song(song));
      if (!query) {
        music.recommendations = songs;
        if (shuffle) {
          for (let i = songs.length - 1; i > 0; i--) {
            const target = Math.floor(Math.random() * (i + 1));
            const temp = songs[i];
            songs[i] = songs[target];
            songs[target] = temp;
          }
        }
      }
      this.songs = songs;
      this.notice = query && value.collection_failed ? '本机暂时无法连接音乐来源' : '';
    }).catch((error: Object) => {
      if (ticket === this.generation) this.notice = describe(error);
    }).finally(() => {
      if (ticket !== this.generation) return;
      this.waiting = false;
      if (!query) {
        const delay = this.result?.refreshing ? 3000 : 60000;
        this.polling = setTimeout(() => this.load(true), delay);
      }
    });
  }

  private search(text: string): void {
    const query = text.trim().slice(0, 100);
    if (!query) return;
    this.query = query;
    this.searched = query;
    this.page = 1;
    this.navigate('search');
    void this.attempt(() => music.record('search', new HistoryOp('put', undefined, query)));
  }

  private play(song: Song, queue: Song[]): void {
    if (this.view.current?.key() === song.key()) void music.toggle();
    else void music.play(song, queue);
  }

  private fullPlayer(): void {
    if (!this.view.current || this.screen === 'player') return;
    this.beforePlayer = this.screen;
    this.showLyrics = false;
    this.navigate('player');
  }

  private async attempt(action: () => Promise<void>): Promise<void> {
    try { await action(); }
    catch (error) {
      this.notice = describe(error as Object);
      promptAction.showToast({ message: this.notice });
    }
  }

  private async download(source: string, trackId: string, title: string): Promise<void> {
    if (this.downloading) return;
    this.downloading = true;
    try {
      promptAction.showToast({ message: '正在下载 · ' + title });
      const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
      if (await saveSong(context, source, trackId)) promptAction.showToast({ message: '歌曲已保存' });
    } catch (error) {
      promptAction.showToast({ message: describe(error as Object) });
    } finally {
      this.downloading = false;
    }
  }

  private async loadRecordings(page: number): Promise<void> {
    this.loadingRecordings = true;
    this.recordingError = false;
    try {
      const result = await downloadableSongs(page);
      this.recordings = result.recordings;
      this.recordingPage = page;
      this.moreRecordings = result.has_more;
    } catch (_) {
      this.recordingError = true;
    } finally {
      this.loadingRecordings = false;
    }
  }

  private clock(value: number): string {
    const total = Math.max(0, Math.floor(value / 1000));
    return Math.floor(total / 60) + ':' + String(total % 60).padStart(2, '0');
  }

  private async copy(value: string): Promise<void> {
    await pasteboard.getSystemPasteboard().setData(pasteboard.createData(pasteboard.MIMETYPE_TEXT_PLAIN, value));
    promptAction.showToast({ message: '已复制' });
  }

  private async share(value: string): Promise<void> {
    const context = this.getUIContext().getHostContext() as common.UIAbilityContext;
    const data = new systemShare.SharedData({
      utd: uniformTypeDescriptor.UniformDataType.HYPERLINK,
      content: value,
      title: '听见音乐'
    });
    const controller = new systemShare.ShareController(data);
    await controller.show(context, { previewMode: systemShare.SharePreviewMode.DETAIL,
      selectionMode: systemShare.SelectionMode.SINGLE });
  }

  private editMark(kind: string, song: Song): void {
    if (!this.view.email) {
      this.navigate('mine');
      promptAction.showToast({ message: '登录后可保存到个人空间' });
    } else void this.attempt(() => music.mark(kind, song, !music.marked(kind, song)));
  }

  private personalEntries(): HistoryItem[] {
    if (this.tab === 'recent') return this.view.profile.recent.items;
    if (this.tab === 'like') return this.view.profile.like;
    return this.view.profile.favorite;
  }

  private async pickAvatar(): Promise<void> {
    const photo = new picker.PhotoViewPicker();
    const options = new picker.PhotoSelectOptions();
    options.MIMEType = picker.PhotoViewMIMETypes.IMAGE_TYPE;
    options.maxSelectNumber = 1;
    const result = await photo.select(options);
    if (!result.photoUris.length) return;
    const file = fileIo.openSync(result.photoUris[0], fileIo.OpenMode.READ_ONLY);
    try {
      const length = fileIo.statSync(file.fd).size;
      if (length <= 0 || length > 2 * 1024 * 1024) {
        promptAction.showToast({ message: '头像不能超过 2 MiB' });
        return;
      }
      const bytes = new ArrayBuffer(length);
      const read = fileIo.readSync(file.fd, bytes);
      const data = new Uint8Array(bytes, 0, read);
      let mime = '';
      if (data[0] === 255 && data[1] === 216 && data[2] === 255) mime = 'image/jpeg';
      if (data[0] === 137 && data[1] === 80 && data[2] === 78 && data[3] === 71) mime = 'image/png';
      if (data[0] === 82 && data[1] === 73 && data[2] === 70 && data[3] === 70 &&
        data[8] === 87 && data[9] === 69 && data[10] === 66 && data[11] === 80) mime = 'image/webp';
      if (!mime) { promptAction.showToast({ message: '请选择 JPEG、PNG 或 WebP' }); return; }
      await music.avatar(mime, new util.Base64Helper().encodeToStringSync(data));
    } finally { fileIo.closeSync(file); }
  }

  private submit(resend: boolean = false): void {
    if (this.busy) return;
    this.busy = true;
    void this.attempt(async () => {
      try {
        if (this.view.pending && !resend) {
          await music.verify(this.code);
          this.password = '';
          this.code = '';
        } else if (this.authMode === 'register') {
          await music.register(this.email, this.password);
          this.code = '';
        } else {
          await music.login(this.email, this.password, this.authMode === 'recover' ? this.recovery : undefined);
          this.password = '';
          this.recovery = '';
        }
      } finally { this.busy = false; }
    });
  }

  @Builder
  cover(song: Song, size: number) {
    Stack() {
      Text('♪').fontSize(size / 3).fontColor(PINE);
      if (song.cover_url) Image(song.cover_url).width('100%').height('100%').objectFit(ImageFit.Cover);
    }.width(size).height(size).backgroundColor(SAGE).borderRadius(size > 100 ? 22 : 10).clip(true);
  }

  @Builder
  songRow(song: Song, queue: Song[]) {
    Row({ space: 5 }) {
      Row({ space: 9 }) {
        this.cover(song, 44);
        Column({ space: 4 }) {
          Text(song.title).fontSize(15).fontWeight(FontWeight.Medium).fontColor(INK).maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis });
          Text(song.artist + ' · ' + song.sourceName()).fontSize(12).fontColor(MUTED).maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis });
        }.layoutWeight(1).alignItems(HorizontalAlign.Start);
        Text('▶').fontSize(15).fontColor(PINE);
      }.layoutWeight(1).onClick(() => {
          if (this.showQueue) {
            if (this.view.current?.key() !== song.key()) void music.play(song, queue);
            this.showQueue = false;
          } else this.play(song, queue);
        });
      this.downloadButton(song.source, song.source_track_id, song.title);
    }.width('100%').padding({ left: 10, right: 6, top: 7, bottom: 7 }).borderRadius(14)
      .border({ width: 1, color: LINE }).backgroundColor(this.view.current?.key() === song.key() ? SAGE : SURFACE);
  }

  @Builder
  downloadButton(source: string, trackId: string, title: string) {
    Button('↓').width(44).height(44).fontSize(22).fontColor(PINE).backgroundColor(SAGE)
      .enabled(!this.downloading).accessibilityText('下载 ' + title)
      .onClick(() => void this.download(source, trackId, title));
  }

  @Builder
  recordingShelf() {
    if (this.recordings.length || this.recordingPage > 1) {
      Column({ space: 5 }) {
        Text('可下载录音').fontSize(18).fontWeight(FontWeight.Bold).fontColor(PINE);
        ForEach(this.recordings, (row: Recording) => {
          Row({ space: 8 }) {
            Column({ space: 3 }) {
              Text(row.title).fontSize(15).fontColor(INK).maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis });
              Text(row.artist).fontSize(12).fontColor(MUTED);
            }.layoutWeight(1).alignItems(HorizontalAlign.Start);
            this.downloadButton(row.source, row.source_track_id, row.title);
          }.width('100%').padding({ left: 10, right: 6 }).borderRadius(12).backgroundColor(SURFACE);
        }, (row: Recording) => row.source + ':' + row.source_track_id);
        if (this.recordingError) Text('暂时无法加载录音').fontSize(13).fontColor(MUTED);
        if (this.moreRecordings || this.recordingPage > 1) {
          Row({ space: 6 }) {
            Button('上一页').fontColor(PINE).backgroundColor(SAGE)
              .enabled(this.recordingPage > 1 && !this.loadingRecordings)
              .onClick(() => void this.loadRecordings(this.recordingPage - 1));
            Button('下一页').fontColor(PINE).backgroundColor(SAGE)
              .enabled(this.moreRecordings && !this.loadingRecordings)
              .onClick(() => void this.loadRecordings(this.recordingPage + 1));
          }
        }
      }.width('100%').alignItems(HorizontalAlign.Start);
    }
  }

  @Builder
  moodChoices(title: string) {
    Text(title).fontSize(17).fontWeight(FontWeight.Medium).fontColor(INK);
    ForEach(MOODS, (row: string[]) => {
      Row({ space: 6 }) {
        ForEach(row, (mood: string) => {
          Button(mood).layoutWeight(1).height(40).fontSize(13).fontColor(PINE).backgroundColor(SAGE)
            .onClick(() => this.search(mood));
        }, (mood: string) => mood);
      }.width('100%');
    }, (row: string[]) => row[0]);
  }

  @Builder
  browser() {
    Scroll() {
      Column({ space: 12 }) {
        if (this.screen === 'home') {
          Row({ space: 10 }) {
            Column({ space: 9 }) {
              Text('发现好音乐').fontSize(27).fontWeight(FontWeight.Bold).fontColor(PINE);
              Text('酷我 · 网易云 · 酷狗').fontSize(13).fontColor(MUTED);
              Button('▶  随心听').backgroundColor(PINE).enabled(this.songs.length > 0)
                .onClick(() => this.play(this.songs[Math.floor(Math.random() * this.songs.length)], this.songs));
            }.layoutWeight(1).alignItems(HorizontalAlign.Start);
            Text('♫').fontSize(33).fontColor(SAGE).textAlign(TextAlign.Center)
              .width(72).height(72).backgroundColor(PINE).borderRadius(24);
          }.width('100%').padding(20).borderRadius(20).backgroundColor(SAGE)
            .linearGradient({ angle: 125, colors: [[SAGE, 0], ['#E3EDDF', 1]] });
          Button('按歌名或歌手搜索').width('100%').height(43).fontColor(PINE).backgroundColor(SURFACE)
            .border({ width: 1, color: LINE }).onClick(() => this.navigate('search'));
          this.recordingShelf();
          this.moodChoices('此刻想听什么');
          Row({ space: 6 }) {
            Text('为你推荐').fontSize(20).fontWeight(FontWeight.Bold).fontColor(INK).layoutWeight(1);
            Button('换一批').fontColor(PINE).backgroundColor(SAGE).enabled(!this.waiting).onClick(() => this.load(false, true));
          }.width('100%');
          if (!this.searched && !this.view.profile.search.items.length) this.moodChoices('从这里开始听');
        } else {
          Text('搜索歌曲').fontSize(25).fontWeight(FontWeight.Bold).fontColor(INK);
          Row({ space: 8 }) {
            TextInput({ text: this.query, placeholder: '输入歌名或歌手' }).layoutWeight(1).height(46)
              .backgroundColor(SURFACE).fontColor(INK).border({ width: 1, color: LINE }).borderRadius(14)
              .enterKeyType(EnterKeyType.Search).maxLength(100).onChange((value: string) => this.query = value)
              .onSubmit(() => this.search(this.query));
            Button('搜索').height(43).backgroundColor(PINE).enabled(this.query.trim().length > 0)
              .onClick(() => this.search(this.query));
          }.width('100%');
          if (!this.searched && this.view.profile.search.items.length) {
            Button('清空搜索历史').fontColor(PINE).backgroundColor(SAGE)
              .onClick(() => void this.attempt(() => music.record('search', new HistoryOp('clear'))));
            ForEach(this.view.profile.search.items, (entry: HistoryItem) => {
              Row() {
                Text(entry.query ?? '').layoutWeight(1).onClick(() => this.search(entry.query ?? ''));
                Button('删除').fontColor(PINE).backgroundColor(SAGE)
                  .onClick(() => void this.attempt(() => music.record('search', new HistoryOp('remove', entry.key))));
              }.width('100%');
            }, (entry: HistoryItem) => entry.key);
          }
          if (this.searched) Text('本机搜索结果 · ' + this.songs.length + ' 首').fontSize(17).fontWeight(FontWeight.Bold).fontColor(INK);
          if (this.result?.search_sources) {
            Text(this.result.search_sources.map((source: ProviderProgress) => source.name +
              (source.status === 'pending' ? '搜索中' : source.status === 'error' ? '暂不可用' : ' ' + source.count)).join('  '))
              .fontSize(12).fontColor(MUTED);
          }
        }
        if (this.waiting || this.result?.refreshing) {
          Row({ space: 8 }) {
            LoadingProgress().width(21).height(21).color(PINE);
            Text(this.screen === 'search' ? '正在搜索歌曲' : '正在准备推荐').fontSize(13).fontColor(MUTED);
          }
        }
        if (this.notice) {
          Text(this.notice).fontColor(PINE);
          Button('重试').onClick(() => this.load(false));
        }
        ForEach(this.songs, (song: Song) => { this.songRow(song, this.songs); }, (song: Song) => song.key());
        if (this.screen === 'search' && this.searched) {
          if (!this.songs.length && !this.waiting && !this.result?.refreshing && !this.notice)
            Text(this.result?.message || '未找到匹配的歌曲').fontColor(MUTED);
          Row({ space: 12 }) {
            Button('上一页').enabled(this.page > 1 && !this.waiting).onClick(() => { this.page--; this.load(false); });
            Text('第 ' + this.page + ' 页');
            Button('下一页').enabled(this.result?.has_more === true && !this.waiting)
              .onClick(() => { this.page++; this.load(false); });
          }.width('100%').justifyContent(FlexAlign.Center);
        }
        if (this.screen === 'home') Text('作者 · DataShare').fontSize(13).fontColor(PINE);
      }.width('100%').padding({ bottom: 12 }).alignItems(HorizontalAlign.Start);
    }.layoutWeight(1).scrollBar(BarState.Off);
  }

  @Builder
  authForm() {
    Column({ space: 9 }) {
      Text('登录后同步收藏、喜欢、最近播放和搜索历史').fontSize(14);
      if (this.view.pending) {
        Text('验证码已发送到 ' + this.view.pending.email);
        TextInput({ text: this.code, placeholder: '六位验证码' }).type(InputType.Number).maxLength(6)
          .onChange((value: string) => this.code = value);
        Row({ space: 8 }) {
          Button('验证邮箱').enabled(!this.busy && this.code.length === 6).onClick(() => this.submit());
          Button('重新发送').enabled(!this.busy).onClick(() => this.submit(true));
          Button('返回').onClick(() => { this.view.pending = undefined; this.authMode = 'login'; });
        }
      } else {
        TextInput({ text: this.email, placeholder: '邮箱' }).type(InputType.Email)
          .onChange((value: string) => this.email = value);
        TextInput({ text: this.password, placeholder: this.authMode === 'recover' ? '新密码（至少 12 位）' : '密码（至少 12 位）' })
          .type(InputType.Password).maxLength(128).onChange((value: string) => this.password = value);
        if (this.authMode === 'recover') TextInput({ text: this.recovery, placeholder: '恢复码' }).maxLength(32)
          .type(InputType.Password).onChange((value: string) => this.recovery = value);
        Button(this.authMode === 'register' ? '发送验证码' : this.authMode === 'recover' ? '重置密码' : '登录')
          .backgroundColor(PINE).enabled(!this.busy && this.email.includes('@') && this.password.length >= 12)
          .onClick(() => this.submit());
        Row({ space: 8 }) {
          Button(this.authMode === 'login' ? '邮箱注册' : '返回登录').fontColor(PINE).backgroundColor(SAGE)
            .onClick(() => this.authMode = this.authMode === 'login' ? 'register' : 'login');
          Button('找回密码').fontColor(PINE).backgroundColor(SAGE).onClick(() => this.authMode = 'recover');
        }
      }
    }.width('100%').alignItems(HorizontalAlign.Start);
  }

  @Builder
  personal() {
    Scroll() {
      Column({ space: 12 }) {
        Text('我的音乐空间').fontSize(25).fontWeight(FontWeight.Bold).fontColor(INK);
        if (!this.view.email) this.authForm();
        else {
          Row({ space: 7 }) {
            if (this.view.avatar) Image(this.view.avatar).width(44).height(44).borderRadius(22).objectFit(ImageFit.Cover);
            Text(this.view.email).maxLines(1).layoutWeight(1).fontColor(INK).textOverflow({ overflow: TextOverflow.Ellipsis });
            Button('头像').fontColor(PINE).backgroundColor(SAGE).onClick(() => void this.attempt(() => this.pickAvatar()));
            Button('退出').fontColor(PINE).backgroundColor(SAGE).onClick(() => void this.attempt(() => music.logout()));
          }.width('100%').padding(12).borderRadius(14).backgroundColor(SURFACE).border({ width: 1, color: LINE });
          Row({ space: 6 }) {
            Button('最近播放').fontColor(this.tab === 'recent' ? SURFACE : PINE).backgroundColor(this.tab === 'recent' ? PINE : SAGE)
              .onClick(() => { this.tab = 'recent'; this.personalPage = 0; });
            Button('喜欢').fontColor(this.tab === 'like' ? SURFACE : PINE).backgroundColor(this.tab === 'like' ? PINE : SAGE)
              .onClick(() => { this.tab = 'like'; this.personalPage = 0; });
            Button('收藏').fontColor(this.tab === 'favorite' ? SURFACE : PINE).backgroundColor(this.tab === 'favorite' ? PINE : SAGE)
              .onClick(() => { this.tab = 'favorite'; this.personalPage = 0; });
          };
          ForEach(this.personalEntries().slice(this.personalPage * 20, (this.personalPage + 1) * 20), (entry: HistoryItem) => {
            if (entry.song) Row({ space: 6 }) {
              Column() {
                this.songRow(new Song(entry.song), this.personalEntries().filter((item: HistoryItem) => item.song !== undefined)
                  .map((item: HistoryItem) => new Song(item.song as SongData)));
              }.layoutWeight(1);
              Button(this.tab === 'recent' ? '删除' : '取消').fontColor(PINE).backgroundColor(SAGE).onClick(() => {
                if (this.tab === 'recent') void this.attempt(() => music.record('recent', new HistoryOp('remove', entry.key)));
                else if (entry.song) void this.attempt(() => music.mark(this.tab, new Song(entry.song as SongData), false));
              });
            }.width('100%');
          }, (entry: HistoryItem) => entry.key);
          Row({ space: 6 }) {
            Button('上一页').enabled(this.personalPage > 0).onClick(() => this.personalPage--);
            Button('下一页').enabled((this.personalPage + 1) * 20 < this.personalEntries().length)
              .onClick(() => this.personalPage++);
            if (this.tab === 'recent' && this.personalEntries().length) {
              Button('清空记录').fontColor(PINE).backgroundColor(SAGE).onClick(() => {
                AlertDialog.show({ title: '清空最近播放？', message: '此操作会同步到其他设备',
                  primaryButton: { value: '取消', action: () => {} },
                  secondaryButton: { value: '清空', action: () => {
                    this.personalPage = 0;
                    void this.attempt(() => music.record('recent', new HistoryOp('clear')));
                  } } });
              });
            }
          }
        }
        if (this.notice) Text(this.notice).fontColor(PINE);
        Button('服务检查与播放事件').fontColor(PINE).backgroundColor(SAGE).onClick(() => this.navigate('diagnostics'));
        Text('关于听见 · DataShare').fontSize(15);
        Text('仅供个人非商业使用').fontSize(13);
      }.width('100%').alignItems(HorizontalAlign.Start);
    }.layoutWeight(1);
  }

  @Builder
  diagnostics() {
    Scroll() {
      Column({ space: 10 }) {
        Text('服务检查与播放事件').fontSize(24).fontWeight(FontWeight.Bold);
        Row({ space: 8 }) {
          Button('检查连接').onClick(() => void this.attempt(async () => {
            const status = await music.health();
            this.health = status.status === 'ok' && status.database === 'ok' ? '服务与数据库正常' : '服务连接异常';
          }));
          if (this.view.email) Button('检查身份').onClick(() => void this.attempt(async () => {
            await music.identity();
            this.health = '登录有效';
          }));
        }
        Text(this.health);
        Text(this.view.current?.title ?? '尚未播放');
        Text(this.clock(this.view.position) + ' / ' + this.clock(this.view.duration));
        if (this.view.current) Button(this.view.playing ? '暂停' : '继续播放').onClick(() => void music.toggle());
        ForEach(this.view.events, (event: string) => { Text(event).fontSize(13); });
      }.width('100%').alignItems(HorizontalAlign.Start);
    }.layoutWeight(1);
  }

  @Builder
  player(song: Song) {
    Column({ space: 8 }) {
      Row() {
        Button('收起').fontColor(PINE).backgroundColor(SAGE).onClick(() => this.navigate(this.beforePlayer));
        Blank();
        Text('正在播放').fontSize(14).fontColor(MUTED);
        Blank();
        this.downloadButton(song.source, song.source_track_id, song.title);
        Button('分享').fontColor(PINE).backgroundColor(SAGE).onClick(() => void this.attempt(() => this.share(song.share())));
      }.width('100%');
      if (this.showLyrics) {
        List({ scroller: this.lyricScroller, space: 15 }) {
          if (!this.view.lyrics.length) ListItem() { Text(this.view.lyricMessage); }
          ForEach(this.view.lyrics, (lyric: Lyric, index: number) => {
            ListItem() {
              Text(lyric.text).fontSize(index === this.currentLyric() ? 22 : 16)
                .fontColor(index === this.currentLyric() ? PINE : INK);
            }
          });
        }.layoutWeight(1).width('100%').onTouch((event: TouchEvent) => {
          if (event.type === TouchType.Down) this.nextFollow = Date.now() + 5000;
        });
      }
      Column({ space: 5 }) {
        if (!this.showLyrics) this.cover(song, 200);
        Text(song.title).fontSize(25).fontWeight(FontWeight.Bold).fontColor(INK).maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis });
        Text(song.artist + ' · ' + song.sourceName()).fontSize(14).fontColor(MUTED);
        if (!this.showLyrics && this.currentLyric() >= 0) {
          Text(this.view.lyrics[this.currentLyric()].text).fontColor(PINE).maxLines(1);
          if (this.currentLyric() + 1 < this.view.lyrics.length) Text(this.view.lyrics[this.currentLyric() + 1].text).maxLines(1);
        }
        if (!this.showLyrics) Text('上划下一首 · 下划上一首').fontSize(12).fontColor(MUTED);
      }.width('100%').translate({ y: this.drag }).gesture(
        PanGesture({ direction: PanDirection.Vertical, fingers: 1, distance: 12 })
          .onActionStart(() => this.swipeStarted = Date.now())
          .onActionUpdate((event: GestureEvent) => {
            if (!this.view.loading) this.drag = Math.max(-96, Math.min(event.offsetY * 0.65, 96));
          })
          .onActionEnd((event: GestureEvent) => {
            if (!this.view.loading && Date.now() - this.swipeStarted <= 900 && Math.abs(event.offsetY) >= 56) {
              void music.step(event.offsetY < 0 ? 1 : -1);
            }
            this.getUIContext().animateTo({ duration: 180 }, () => this.drag = 0);
          })
          .onActionCancel(() => this.getUIContext().animateTo({ duration: 180 }, () => this.drag = 0))
      );
      Row({ space: 6 }) {
        Button(music.marked('favorite', song) ? '★ 已收藏' : '☆ 收藏').fontColor(PINE).backgroundColor(SAGE)
          .onClick(() => this.editMark('favorite', song));
        Button(music.marked('like', song) ? '♥ 已喜欢' : '♡ 喜欢').fontColor(PINE).backgroundColor(SAGE)
          .onClick(() => this.editMark('like', song));
        Button('复制链接').fontColor(PINE).backgroundColor(SAGE)
          .onClick(() => void this.attempt(() => this.copy(song.share())));
      };
      Slider({ value: this.view.position, min: 0, max: Math.max(1, this.view.duration), step: 1000 })
        .selectedColor(PINE).trackColor(LINE).blockColor(PINE)
        .enabled(!this.view.loading && this.view.duration > 0)
        .onChange((value: number, mode: SliderChangeMode) => {
          if (mode === SliderChangeMode.End || mode === SliderChangeMode.Click) music.seek(value);
        });
      Row() {
        Text(this.clock(this.view.position)).fontSize(12).fontColor(MUTED);
        Blank();
        Text(this.clock(this.view.duration)).fontSize(12).fontColor(MUTED);
      }.width('100%');
      if (this.view.message) Text(this.view.message).fontSize(13).fontColor(PINE);
      Row({ space: 12 }) {
        Button('上一首').fontColor(PINE).backgroundColor(SAGE).onClick(() => void music.step(-1));
        Button(this.view.playing || this.view.loading ? '❚❚' : '▶').width(54).height(54).backgroundColor(PINE)
          .accessibilityText(this.view.playing || this.view.loading ? '暂停' : '播放').onClick(() => void music.toggle());
        Button('下一首').fontColor(PINE).backgroundColor(SAGE).onClick(() => void music.step(1));
      }.width('100%').justifyContent(FlexAlign.Center);
      Row() {
        Button(this.showLyrics ? '封面' : '歌词').fontColor(PINE).backgroundColor(SAGE)
          .onClick(() => { this.showLyrics = !this.showLyrics; this.nextFollow = 0; this.observePlayer(); });
        Blank();
        Button('此刻歌单').fontColor(PINE).backgroundColor(SAGE).onClick(() => this.showQueue = true);
      }.width('100%');
    }.layoutWeight(1).width('100%').justifyContent(FlexAlign.Center);
  }

  @Builder
  miniPlayer(song: Song) {
    Column() {
      Progress({ value: this.view.position, total: Math.max(1, this.view.duration), type: ProgressType.Linear })
        .color(PINE).width('100%');
      Row({ space: 6 }) {
        this.cover(song, 42);
        Column({ space: 3 }) {
          Text(song.title).fontSize(14).fontColor(INK).fontWeight(FontWeight.Medium).maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis });
          Text(this.view.message || song.sourceName()).fontSize(12).fontColor(MUTED).maxLines(2)
            .textOverflow({ overflow: TextOverflow.Ellipsis });
        }.alignItems(HorizontalAlign.Start).layoutWeight(1).onClick(() => this.fullPlayer());
        Button('‹').width(38).height(40).fontSize(24).fontColor(PINE).backgroundColor(SAGE)
          .accessibilityText('上一首').onClick(() => void music.step(-1));
        Button(this.view.playing || this.view.loading ? '❚❚' : '▶').width(42).height(42).fontSize(15).backgroundColor(PINE)
          .accessibilityText(this.view.playing || this.view.loading ? '暂停' : '播放').onClick(() => void music.toggle());
        Button('›').width(38).height(40).fontSize(24).fontColor(PINE).backgroundColor(SAGE)
          .accessibilityText('下一首').onClick(() => void music.step(1));
        this.downloadButton(song.source, song.source_track_id, song.title);
      }.width('100%').padding({ left: 11, right: 11, top: 6, bottom: 6 });
    }.width('100%').backgroundColor(SURFACE).borderRadius(13).clip(true);
  }

  @Builder
  navigationTab(label: string, destination: string, selected: boolean) {
    Button(label).layoutWeight(1).height(43).fontSize(15)
      .fontWeight(selected ? FontWeight.Bold : FontWeight.Medium).fontColor(selected ? PINE : MUTED)
      .backgroundColor(selected ? SAGE : SURFACE).onClick(() => {
        if (this.screen !== destination) this.navigate(destination);
      });
  }

  build() {
    Stack() {
      Column({ space: 8 }) {
        if (this.screen !== 'player') Row({ space: 6 }) {
          Image($r('app.media.listen_icon')).width(34).height(34);
          Text('听见').fontSize(23).fontWeight(FontWeight.Bold).fontColor(INK);
          Blank();
          if (this.screen === 'home') Button('分享首页').fontSize(13).fontColor(PINE).backgroundColor(SAGE)
            .onClick(() => void this.attempt(() => this.share(ORIGIN)));
        }.width('100%').height(52);
        if (this.screen === 'home' || this.screen === 'search') this.browser();
        if (this.screen === 'mine') this.personal();
        if (this.screen === 'diagnostics') this.diagnostics();
        if (this.screen === 'player' && this.view.current) this.player(this.view.current);
        if (this.screen === 'share' && this.view.shared) {
          Column({ space: 12 }) {
            this.cover(this.view.shared, 150);
            Text(this.view.shared.title).fontSize(24);
            Text(this.view.shared.artist);
            Button('验证并播放').backgroundColor(PINE).onClick(() => {
              if (this.view.shared) this.play(this.view.shared, [this.view.shared]);
            });
            this.downloadButton(this.view.shared.source, this.view.shared.source_track_id, this.view.shared.title);
            Text(this.view.message);
          }.layoutWeight(1).width('100%');
        }
        if (this.screen !== 'player') {
          if (this.view.current) this.miniPlayer(this.view.current);
          Row({ space: 7 }) {
            this.navigationTab('发现', 'home', this.screen === 'home');
            this.navigationTab('搜索', 'search', this.screen === 'search');
            this.navigationTab('我的', 'mine', this.screen === 'mine' || this.screen === 'diagnostics');
          }.width('100%').padding(5).backgroundColor(SURFACE).borderRadius(15).border({ width: 1, color: LINE });
        }
      }.width('100%').height('100%').padding({ left: 17, right: 17, top: 8, bottom: 8 });
      if (this.showQueue || this.view.recovery) {
        Column({ space: 13 }) {
          if (this.view.recovery) {
            Text('保存恢复码').fontSize(23);
            Text('此码用于重置密码，请妥善保存');
            Text(this.view.recovery).copyOption(CopyOptions.InApp).fontColor(PINE);
            Row({ space: 8 }) {
              Button('复制恢复码').onClick(() => void this.attempt(() => this.copy(this.view.recovery)));
              Button('已保存').onClick(() => this.view.recovery = '');
            }
          } else {
            Text('此刻歌单 · ' + this.view.queue.length + ' 首').fontSize(23);
            List({ space: 5 }) {
              ForEach(this.view.queue, (song: Song) => {
                ListItem() { this.songRow(song, this.view.queue); }
              }, (song: Song) => song.key());
            }.height(250).width('100%');
            Button('关闭').onClick(() => this.showQueue = false);
          }
        }.padding(20).borderRadius(16).width('90%').backgroundColor(SURFACE).shadow({ radius: 18, color: '#193C30' });
      }
    }.alignContent(Alignment.Center).width('100%').height('100%').backgroundColor(PAPER);
  }
}
