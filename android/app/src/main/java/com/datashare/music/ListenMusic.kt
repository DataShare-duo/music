package com.datashare.music

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.net.Uri
import android.util.Base64
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import java.io.ByteArrayOutputStream
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

private val Paper = Color(0xFFF8F9FA)
private val Pine = Color(0xFF28624E)
private val Ink = Color(0xFF2C3430)
private val Sage = Color(0xFFEDF4EF)
private val Muted = Color(0xFF56675D)
private val Line = Color(0xFFE1E8DF)
private val ListenColors = lightColorScheme(
    primary = Pine, onPrimary = Color.White, primaryContainer = Sage, onPrimaryContainer = Pine,
    secondary = Pine, onSecondary = Color.White, secondaryContainer = Sage, onSecondaryContainer = Pine,
    background = Paper, onBackground = Ink, surface = Color.White, onSurface = Ink,
    surfaceVariant = Sage, onSurfaceVariant = Muted, outline = Color(0xFF798980), outlineVariant = Line
)
private val Moods = listOf("华语流行", "抖音热歌", "民谣", "治愈", "轻音乐", "经典华语")

@Composable
fun ListenMusic(engine: MusicEngine, link: Uri?, visible: Boolean, share: (String) -> Unit, handled: () -> Unit) {
    val account = engine.personal
    val ui = rememberCoroutineScope()
    val context = LocalContext.current
    val focus = LocalFocusManager.current
    var screen by remember { mutableStateOf("home") }
    var previous by remember { mutableStateOf("home") }
    var query by remember { mutableStateOf("") }
    var committed by remember { mutableStateOf("") }
    var page by remember { mutableIntStateOf(1) }
    var version by remember { mutableIntStateOf(0) }
    var result by remember { mutableStateOf(JSONObject()) }
    var songs by remember { mutableStateOf(emptyList<Song>()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var notification by remember { mutableStateOf("") }
    var shared by remember { mutableStateOf<Song?>(null) }
    var showQueue by remember { mutableStateOf(false) }
    val snack = remember { SnackbarHostState() }
    fun notify(text: String) { notification = text }
    val downloads = rememberSongDownloads(::notify)
    fun action(work: suspend () -> Unit) {
        ui.launch {
            try { work() }
            catch (problem: CancellationException) { throw problem }
            catch (problem: Exception) { notify(problem.userMessage()) }
        }
    }
    fun openPlayer() {
        if (engine.current != null && screen != "player") { previous = screen; screen = "player" }
    }
    fun search(text: String) {
        val keyword = text.trim().take(100)
        if (keyword.isBlank()) return
        focus.clearFocus()
        query = keyword
        committed = keyword
        page = 1
        songs = emptyList()
        result = JSONObject()
        screen = "search"
        version++
        action { account.record("search", obj("type" to "put", "query" to keyword)) }
    }
    fun navigate(destination: String) {
        if (screen == destination) return
        focus.clearFocus()
        screen = destination
        if (destination == "home" || destination == "search") {
            songs = emptyList()
            result = JSONObject()
            error = ""
            loading = destination == "home" || committed.isNotBlank()
        }
    }
    fun toggleMark(kind: String, song: Song) {
        if (account.email.isBlank()) {
            notify("登录后可保存到个人空间")
            screen = "mine"
        } else action { account.mark(kind, song, !account.isMarked(kind, song)) }
    }
    fun copy(value: String) {
        val clipboard = context.getSystemService(ClipboardManager::class.java)
        clipboard.setPrimaryClip(ClipData.newPlainText("听见音乐", value))
        notify("已复制")
    }

    LaunchedEffect(link) {
        if (link != null) {
            val source = link.getQueryParameter("s").orEmpty()
            val track = link.getQueryParameter("t").orEmpty()
            val valid = (link.scheme == "tingjian" && link.host == "song") ||
                (link.scheme == "https" && link.host == "music-share.bot.cd" && link.path == "/song")
            if (valid && source in sources && track.matches(Regex("[A-Za-z0-9_-]{1,100}"))) {
                shared = Song(0, source, track, link.getQueryParameter("q").orEmpty().take(100).ifBlank { "分享歌曲" },
                    link.getQueryParameter("a").orEmpty().take(200).ifBlank { "未知歌手" }, "", "", 0.0, "")
                screen = "share"
            } else if (link.scheme == "tingjian" && link.host == "home") screen = "home"
            handled()
        }
    }

    LaunchedEffect(screen, committed, page, version, visible) {
        if (!visible || (screen != "home" && screen != "search") || (screen == "search" && committed.isEmpty())) return@LaunchedEffect
        val onHome = screen == "home"
        loading = songs.isEmpty()
        while (true) {
            try {
                result = if (onHome) engine.api.request("/home?refill=true") else searchOnDevice(committed, page, engine.api)
                val list = result.rows("items").map(Song::read)
                songs = if (onHome && version % 2 == 1) list.shuffled() else list
                if (onHome) engine.recommendations = list
                error = if (!onHome && result.optBoolean("collection_failed")) "暂时无法连接音乐来源" else ""
            } catch (problem: CancellationException) { throw problem }
            catch (problem: Exception) { error = problem.userMessage() }
            loading = false
            if (!onHome) break
            delay(if (result.optBoolean("refreshing")) 3000 else 60000)
        }
    }
    LaunchedEffect(visible, screen == "mine") {
        if (visible) {
            try { account.load() }
            catch (problem: CancellationException) { throw problem }
            catch (problem: Exception) { if (screen == "mine") notify(problem.userMessage()) }
        }
    }
    LaunchedEffect(notification) {
        if (notification.isNotBlank()) {
            snack.showSnackbar(notification)
            notification = ""
        }
    }
    BackHandler(screen != "home" || showQueue) {
        when {
            showQueue -> showQueue = false
            screen == "player" -> screen = previous
            screen == "diagnostics" -> navigate("mine")
            else -> navigate("home")
        }
    }

    MaterialTheme(colorScheme = ListenColors) {
        Scaffold(
            containerColor = Paper, snackbarHost = { SnackbarHost(snack) },
            bottomBar = {
                if (screen != "player") Column {
                    engine.current?.let { MiniPlayer(engine, it, downloads, ::openPlayer) }
                    if (engine.current == null && engine.message.isNotBlank() && screen in setOf("home", "search")) {
                        Text(engine.message, Modifier.fillMaxWidth().background(Sage).padding(12.dp), style = MaterialTheme.typography.bodySmall)
                    }
                    HorizontalDivider(color = Line)
                    NavigationBar(containerColor = Color.White, tonalElevation = 0.dp) {
                        NavigationBarItem(screen == "home", { navigate("home") },
                            icon = { Icon(Icons.Filled.Home, null) }, label = { Text("发现") })
                        NavigationBarItem(screen == "search", { navigate("search") },
                            icon = { Icon(Icons.Filled.Search, null) }, label = { Text("搜索") })
                        NavigationBarItem(screen == "mine" || screen == "diagnostics", { navigate("mine") },
                            icon = { Icon(Icons.Filled.Person, null) }, label = { Text("我的") })
                    }
                }
            }
        ) { padding ->
            Column(Modifier.fillMaxSize().padding(padding).padding(horizontal = 18.dp)) {
                if (screen != "player") {
                    Row(Modifier.fillMaxWidth().heightIn(min = 60.dp), verticalAlignment = Alignment.CenterVertically) {
                        Icon(painterResource(R.drawable.ic_launcher), null,
                            Modifier.size(34.dp).clip(RoundedCornerShape(10.dp)), tint = Color.Unspecified)
                        Text("听见", Modifier.padding(start = 10.dp), style = MaterialTheme.typography.titleLarge,
                            fontWeight = FontWeight.Bold, color = Ink)
                        Spacer(Modifier.weight(1f))
                        if (screen == "home") IconButton({ share(BuildConfig.MUSIC_ORIGIN) }) {
                            Icon(Icons.Filled.Share, "分享首页", tint = Pine)
                        }
                    }
                }
                when (screen) {
                    "home", "search" -> LazyColumn(
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                        contentPadding = PaddingValues(top = 5.dp, bottom = 18.dp)
                    ) {
                        if (screen == "home") {
                            item {
                                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp))
                                    .background(Brush.linearGradient(listOf(Sage, Color(0xFFE3EDDF))))
                                    .padding(20.dp), verticalAlignment = Alignment.CenterVertically) {
                                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Text("发现好音乐", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, color = Pine)
                                        Text("酷我 · 网易云 · 酷狗", color = Muted, style = MaterialTheme.typography.bodySmall)
                                        Button({ songs.randomOrNull()?.let { engine.play(it, songs) } }, enabled = songs.isNotEmpty()) {
                                            Icon(Icons.Filled.PlayArrow, null, Modifier.size(18.dp))
                                            Text("随心听", Modifier.padding(start = 5.dp))
                                        }
                                    }
                                    Box(Modifier.size(72.dp).clip(RoundedCornerShape(24.dp)).background(Pine),
                                        contentAlignment = Alignment.Center) { Text("♫", color = Sage, fontSize = 33.sp) }
                                }
                            }
                            item {
                                OutlinedButton({ navigate("search") }, Modifier.fillMaxWidth()) {
                                    Icon(Icons.Filled.Search, null, Modifier.size(19.dp))
                                    Text("按歌名或歌手搜索", Modifier.padding(start = 7.dp))
                                }
                            }
                            item { DownloadShelf(downloads) }
                            item {
                                MoodChoices("此刻想听什么", ::search)
                            }
                            item {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text("为你推荐", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                                    OutlinedButton({ version++ }, enabled = !loading) { Text("换一批") }
                                }
                            }
                        } else {
                            item {
                                Column(verticalArrangement = Arrangement.spacedBy(7.dp)) {
                                    Text("搜索歌曲", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        OutlinedTextField(query, { query = it.take(100) }, Modifier.weight(1f),
                                            placeholder = { Text("输入歌名或歌手") }, shape = RoundedCornerShape(14.dp),
                                            leadingIcon = { Icon(Icons.Filled.Search, null) }, singleLine = true,
                                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                                            keyboardActions = KeyboardActions(onSearch = { search(query) }))
                                        Button({ search(query) }, enabled = query.isNotBlank()) { Text("搜索") }
                                    }
                                }
                            }
                            val history = account.history("search")
                            if (committed.isEmpty() && history.isEmpty()) item {
                                MoodChoices("从这里开始听", ::search)
                            }
                            if (committed.isEmpty() && history.isNotEmpty()) {
                                item {
                                    TextButton({ action { account.record("search", obj("type" to "clear")) } }) {
                                        Text("清空搜索历史")
                                    }
                                }
                                items(history.take(20)) { entry ->
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(entry.text("query"), Modifier.weight(1f).clickable { search(entry.text("query")) })
                                        TextButton({ action { account.record("search", obj("type" to "remove", "key" to entry.text("key"))) } }) { Text("删除") }
                                    }
                                }
                            }
                            if (committed.isNotBlank()) item {
                                Text("本机搜索结果 · ${songs.size} 首", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                            }
                            val progress = result.rows("search_sources")
                            if (progress.isNotEmpty()) item {
                                Text(progress.joinToString("  ") {
                                    it.text("name") + when (it.text("status")) {
                                        "pending" -> "搜索中"
                                        "error" -> "暂不可用"
                                        else -> " " + it.optInt("count")
                                    }
                                }, color = Muted, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        if (loading || result.optBoolean("refreshing")) item {
                            LinearProgressIndicator(Modifier.fillMaxWidth())
                            Text(if (screen == "search") "正在搜索歌曲" else "正在准备推荐", color = Muted,
                                style = MaterialTheme.typography.bodySmall)
                        }
                        if (error.isNotBlank()) item { Text(error, color = Pine); TextButton({ version++ }) { Text("重试") } }
                        items(songs, key = { it.key }) { song ->
                            SongRow(song, engine.current?.key == song.key, downloads) {
                                if (engine.current?.key == song.key) engine.toggle() else engine.play(song, songs)
                            }
                        }
                        if (screen == "search" && committed.isNotBlank()) item {
                            if (songs.isEmpty() && !loading && !result.optBoolean("refreshing") && error.isBlank())
                                Text(result.text("message").ifBlank { "未找到匹配的歌曲" }, color = Muted)
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceAround,
                                verticalAlignment = Alignment.CenterVertically) {
                                TextButton({ page--; songs = emptyList() }, enabled = page > 1 && !loading) { Text("上一页") }
                                Text("第 $page 页")
                                TextButton({ page++; songs = emptyList() }, enabled = result.optBoolean("has_more") && !loading) { Text("下一页") }
                            }
                        }
                        if (screen == "home") item { Text("作者 · DataShare", color = Muted, style = MaterialTheme.typography.bodySmall) }
                    }
                    "mine" -> AccountScreen(engine, { screen = "diagnostics" }, ::action,
                        { value -> copy(value) }, downloads) { song, list -> engine.play(song, list) }
                    "diagnostics" -> Diagnostics(engine, ::action)
                    "player" -> engine.current?.let { song ->
                        FullPlayer(engine, song, downloads, { screen = previous }, { showQueue = true },
                            { toggleMark("favorite", song) }, { toggleMark("like", song) }, { share(song.share()) },
                            { copy(song.share()) })
                    }
                    "share" -> shared?.let { song ->
                        Cover(song, 150)
                        Text(song.title, style = MaterialTheme.typography.headlineMedium)
                        Text(song.artist)
                        Button({ engine.play(song, listOf(song)) }) { Text("验证并播放") }
                        SongDownloadButton(song, downloads)
                        Text(engine.message)
                    }
                }
            }
        }
        if (showQueue) AlertDialog(
            onDismissRequest = { showQueue = false },
            title = { Text("此刻歌单 · " + engine.queue.size + " 首") },
            text = {
                LazyColumn(Modifier.heightIn(max = 380.dp)) {
                    items(engine.queue, key = { it.key }) { song ->
                        SongRow(song, song.key == engine.current?.key, downloads) {
                            if (song.key != engine.current?.key) engine.play(song, engine.queue)
                            showQueue = false
                        }
                    }
                }
            },
            confirmButton = { TextButton({ showQueue = false }) { Text("关闭") } }
        )
    }
}

@Composable
private fun MoodChoices(title: String, choose: (String) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        Moods.chunked(3).forEach { row ->
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                row.forEach { mood ->
                    FilledTonalButton({ choose(mood) }, Modifier.weight(1f),
                        contentPadding = PaddingValues(horizontal = 3.dp, vertical = 7.dp)) {
                        Text(mood, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
}

@Composable
private fun Cover(song: Song, size: Int) {
    Box(Modifier.size(size.dp).clip(RoundedCornerShape(if (size > 100) 22.dp else 10.dp))
        .background(Sage), contentAlignment = Alignment.Center) {
        Text("♪", color = Pine, fontSize = (size / 3).sp)
        if (song.cover.isNotEmpty()) AsyncImage(song.cover, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
    }
}

@Composable
private fun SongRow(song: Song, selected: Boolean, downloads: SongDownloads, play: () -> Unit) {
    Surface(modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp),
        color = if (selected) Sage else Color.White, border = BorderStroke(1.dp, Line)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Row(Modifier.weight(1f).clickable(onClick = play).padding(9.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Cover(song, 44)
                Column(Modifier.weight(1f).padding(horizontal = 10.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(song.title, style = MaterialTheme.typography.titleSmall,
                        fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(song.artist + " · " + song.sourceName, color = Muted,
                        style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                Icon(Icons.Filled.PlayArrow, null, Modifier.size(22.dp), tint = Pine)
            }
            SongDownloadButton(song, downloads)
        }
    }
}

@Composable
private fun DownloadShelf(downloads: SongDownloads) {
    var page by remember { mutableIntStateOf(1) }
    var revision by remember { mutableIntStateOf(0) }
    var recordings by remember { mutableStateOf(emptyList<Song>()) }
    var more by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    LaunchedEffect(page, revision) {
        busy = true
        error = ""
        try {
            val result = downloadableSongs(page)
            recordings = result.rows("recordings").map(Song::read)
            more = result.optBoolean("has_more")
        } catch (problem: CancellationException) { throw problem }
        catch (problem: Exception) { error = problem.userMessage("暂时无法加载录音") }
        finally { busy = false }
    }
    if (recordings.isNotEmpty() || page > 1) Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text("可下载录音", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        recordings.forEach { song ->
            Row(Modifier.fillMaxWidth().background(Sage, RoundedCornerShape(10.dp)).padding(start = 12.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(song.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(song.artist, style = MaterialTheme.typography.bodySmall, color = Muted)
                }
                SongDownloadButton(song, downloads)
            }
        }
        if (error.isNotEmpty()) TextButton({ revision++ }) { Text("加载失败，点击重试") }
        if (page > 1 || more) Row {
            TextButton({ page-- }, enabled = page > 1 && !busy) { Text("上一页") }
            TextButton({ page++ }, enabled = more && !busy && error.isEmpty()) { Text("下一页") }
        }
    }
}

@Composable
private fun MiniPlayer(engine: MusicEngine, song: Song, downloads: SongDownloads, open: () -> Unit) {
    Surface(color = Color.White, modifier = Modifier.fillMaxWidth()) {
        Column {
            LinearProgressIndicator(
                progress = { if (engine.duration > 0) (engine.position.toFloat() / engine.duration).coerceIn(0f, 1f) else 0f },
                modifier = Modifier.fillMaxWidth(), trackColor = Line
            )
            Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                Row(Modifier.weight(1f).clip(RoundedCornerShape(10.dp)).clickable(onClick = open),
                    verticalAlignment = Alignment.CenterVertically) {
                    Cover(song, 42)
                    Column(Modifier.padding(start = 9.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(song.title, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(engine.message.ifBlank { song.sourceName }, color = Muted,
                            style = MaterialTheme.typography.bodySmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    }
                }
                IconButton({ engine.step(-1) }) { Icon(painterResource(android.R.drawable.ic_media_previous), "上一首", tint = Pine) }
                FilledIconButton(engine::toggle) { PlayControlIcon(engine.playing || engine.loading) }
                IconButton({ engine.step(1) }) { Icon(painterResource(android.R.drawable.ic_media_next), "下一首", tint = Pine) }
                SongDownloadButton(song, downloads)
            }
        }
    }
}

@Composable
private fun PlayControlIcon(pausing: Boolean) {
    if (pausing) Icon(painterResource(android.R.drawable.ic_media_pause), "暂停")
    else Icon(Icons.Filled.PlayArrow, "播放")
}

@Composable
private fun FullPlayer(engine: MusicEngine, song: Song, downloads: SongDownloads, close: () -> Unit, queue: () -> Unit,
                       favorite: () -> Unit, like: () -> Unit, share: () -> Unit, copy: () -> Unit) {
    var showLyrics by remember { mutableStateOf(false) }
    var drag by remember(song.key) { mutableFloatStateOf(0f) }
    val offset by animateFloatAsState(drag, tween(if (drag == 0f) 180 else 35), label = "上下划切歌")
    val active = engine.lyrics.indexOfLast { it.time >= 0 && it.time <= engine.position }
    val lyricsState = rememberLazyListState()
    LaunchedEffect(active, showLyrics, lyricsState.isScrollInProgress) {
        if (showLyrics && active >= 0 && !lyricsState.isScrollInProgress) {
            delay(650)
            if (!lyricsState.isScrollInProgress) lyricsState.scrollToItem((active - 2).coerceAtLeast(0))
        }
    }
    Column(Modifier.fillMaxHeight()) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically) {
            TextButton(close) { Text("收起") }
            Text("正在播放", style = MaterialTheme.typography.titleSmall, color = Muted)
            Row {
                SongDownloadButton(song, downloads)
                IconButton(share) { Icon(Icons.Filled.Share, "分享") }
            }
        }
        if (showLyrics) {
            LazyColumn(Modifier.weight(1f).fillMaxWidth().padding(12.dp), state = lyricsState,
                verticalArrangement = Arrangement.spacedBy(15.dp)) {
                if (engine.lyrics.isEmpty()) item { Text(engine.lyricMessage) }
                itemsIndexed(engine.lyrics) { index, line ->
                    Text(line.text, color = if (active == index) Pine else Muted,
                        fontSize = if (active == index) 22.sp else 16.sp)
                }
            }
        }
        Column(Modifier.fillMaxWidth().then(if (showLyrics) Modifier else Modifier.weight(1f))
            .graphicsLayer { translationY = offset }
            .pointerInput(song.key, engine.loading) {
                var total = 0f
                var started = 0L
                detectVerticalDragGestures(
                    onDragStart = { total = 0f; started = System.currentTimeMillis() },
                    onDragCancel = { drag = 0f },
                    onDragEnd = {
                        val threshold = 56.dp.toPx()
                        if (!engine.loading && System.currentTimeMillis() - started <= 900) {
                            if (total < -threshold) engine.step(1)
                            if (total > threshold) engine.step(-1)
                        }
                        drag = 0f
                    },
                    onVerticalDrag = { change, amount ->
                        change.consume()
                        total += amount
                        drag = (total * 0.65f).coerceIn(-96.dp.toPx(), 96.dp.toPx())
                    }
                )
            }, horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
            if (!showLyrics) {
                BoxWithConstraints(contentAlignment = Alignment.Center) {
                    Cover(song, ((maxWidth.value.coerceAtMost(244f) * .9f).toInt()))
                }
                Spacer(Modifier.height(14.dp))
            }
            Text(song.title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(song.artist + " · " + song.sourceName, color = Muted, style = MaterialTheme.typography.bodyMedium)
            if (!showLyrics && active >= 0) {
                Text(engine.lyrics[active].text, color = Pine, maxLines = 1)
                engine.lyrics.getOrNull(active + 1)?.let { Text(it.text, maxLines = 1) }
            }
            if (!showLyrics) Text("上划下一首 · 下划上一首", color = Muted, style = MaterialTheme.typography.bodySmall)
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceAround) {
            TextButton(favorite) { Text(if (engine.personal.isMarked("favorite", song)) "★ 已收藏" else "☆ 收藏") }
            TextButton(like) { Text(if (engine.personal.isMarked("like", song)) "♥ 已喜欢" else "♡ 喜欢") }
            TextButton(copy) { Text("复制链接") }
        }
        var seek by remember(song.key) { mutableStateOf<Float?>(null) }
        Slider(value = seek ?: engine.position.toFloat(), onValueChange = { seek = it },
            onValueChangeFinished = { seek?.let { engine.seek(it.toLong()) }; seek = null },
            valueRange = 0f..engine.duration.toFloat().coerceAtLeast(1f), enabled = !engine.loading && engine.duration > 0)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(clock(engine.position), color = Muted, style = MaterialTheme.typography.bodySmall)
            Text(clock(engine.duration), color = Muted, style = MaterialTheme.typography.bodySmall)
        }
        if (engine.message.isNotBlank()) Text(engine.message, color = Pine, style = MaterialTheme.typography.bodySmall)
        Row(Modifier.fillMaxWidth().padding(top = 6.dp), horizontalArrangement = Arrangement.Center,
            verticalAlignment = Alignment.CenterVertically) {
            IconButton({ engine.step(-1) }) { Icon(painterResource(android.R.drawable.ic_media_previous), "上一首") }
            FilledIconButton(engine::toggle, Modifier.padding(horizontal = 12.dp).size(56.dp)) {
                PlayControlIcon(engine.playing || engine.loading)
            }
            IconButton({ engine.step(1) }) { Icon(painterResource(android.R.drawable.ic_media_next), "下一首") }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton({ showLyrics = !showLyrics }) { Text(if (showLyrics) "封面" else "歌词") }
            TextButton(queue) { Text("此刻歌单") }
        }
    }
}

private fun clock(ms: Long): String = "%d:%02d".format(ms / 60000, ms / 1000 % 60)

@Composable
private fun AccountScreen(engine: MusicEngine, diagnostics: () -> Unit, action: (suspend () -> Unit) -> Unit,
                          copy: (String) -> Unit, downloads: SongDownloads, play: (Song, List<Song>) -> Unit) {
    val account = engine.personal
    val context = LocalContext.current
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var recovery by remember { mutableStateOf("") }
    var mode by remember { mutableStateOf("login") }
    var kind by remember { mutableStateOf("recent") }
    var page by remember { mutableIntStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var clear by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) action {
            val mime = context.contentResolver.getType(uri).orEmpty()
            val contents = withContext(Dispatchers.IO) {
                val output = ByteArrayOutputStream()
                context.contentResolver.openInputStream(uri)?.use { stream ->
                    val buffer = ByteArray(8192)
                    while (true) {
                        val count = stream.read(buffer)
                        if (count < 0) break
                        output.write(buffer, 0, count)
                        if (output.size() > 2 * 1024 * 1024) throw MusicError(413, "avatar_size", "头像不能超过 2 MiB")
                    }
                }
                Base64.encodeToString(output.toByteArray(), Base64.NO_WRAP)
            }
            account.setAvatar(mime, contents)
        }
    }
    fun submit(work: suspend () -> Unit) {
        if (busy) return
        busy = true
        action { try { work() } finally { busy = false } }
    }

    LazyColumn(verticalArrangement = Arrangement.spacedBy(7.dp)) {
        item { Text("我的音乐空间", style = MaterialTheme.typography.headlineMedium) }
        if (account.email.isBlank()) {
            item { Text("登录后同步收藏、喜欢、最近播放和搜索历史") }
            if (account.registration.isNotBlank()) {
                item {
                    Text("验证码已发送到 " + account.pendingEmail)
                    OutlinedTextField(code, { code = it.filter(Char::isDigit).take(6) }, label = { Text("六位验证码") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), singleLine = true)
                    Row {
                        Button({ submit { account.verify(code); password = ""; account.load() } },
                            enabled = code.length == 6 && !busy) { Text("验证邮箱") }
                        TextButton({ submit { account.register(email, password) } }, enabled = !busy) { Text("重新发送") }
                        TextButton({ account.cancelRegistration(); code = "" }) { Text("返回") }
                    }
                }
            } else {
                item {
                    OutlinedTextField(email, { email = it }, Modifier.fillMaxWidth(), label = { Text("邮箱") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), singleLine = true)
                    OutlinedTextField(password, { password = it.take(128) }, Modifier.fillMaxWidth(),
                        label = { Text(if (mode == "recover") "新密码（至少 12 位）" else "密码（至少 12 位）") },
                        visualTransformation = PasswordVisualTransformation(), singleLine = true)
                    if (mode == "recover") OutlinedTextField(recovery, { recovery = it.take(32) },
                        label = { Text("恢复码") }, visualTransformation = PasswordVisualTransformation(), singleLine = true)
                    val label = when (mode) { "register" -> "发送验证码"; "recover" -> "重置密码"; else -> "登录" }
                    Button({
                        submit {
                            when (mode) {
                                "register" -> account.register(email, password)
                                "recover" -> { account.login(email, password, recovery); password = ""; account.load() }
                                else -> { account.login(email, password); password = ""; account.load() }
                            }
                        }
                    }, enabled = email.contains('@') && password.length >= 12 && !busy) { Text(label) }
                    Row {
                        TextButton({ mode = if (mode == "login") "register" else "login" }) {
                            Text(if (mode == "login") "邮箱注册" else "返回登录")
                        }
                        TextButton({ mode = "recover" }) { Text("找回密码") }
                    }
                }
            }
        } else {
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (account.avatar.contains(',')) AsyncImage(
                        runCatching { Base64.decode(account.avatar.substringAfter(','), Base64.DEFAULT) }.getOrNull(),
                        "头像", Modifier.size(48.dp).clip(RoundedCornerShape(24.dp)), contentScale = ContentScale.Crop)
                    Text(account.email, Modifier.weight(1f).padding(horizontal = 8.dp), maxLines = 1)
                    TextButton({ picker.launch("image/*") }) { Text("头像") }
                    TextButton({ action { account.logout() } }) { Text("退出") }
                }
                Row {
                    listOf("recent" to "最近播放", "like" to "喜欢", "favorite" to "收藏").forEach { (value, text) ->
                        FilterChip(kind == value, { kind = value; page = 0 }, { Text(text) }, Modifier.padding(end = 6.dp))
                    }
                }
            }
            val list = if (kind == "recent") account.history(kind) else account.profile.rows(kind)
            val available = list.mapNotNull { it.optJSONObject("song")?.let(Song::read) }
            items(list.drop(page * 20).take(20), key = { it.text("key") }) { entry ->
                val song = entry.optJSONObject("song")?.let(Song::read)
                if (song != null) Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) { SongRow(song, false, downloads) { play(song, available) } }
                    TextButton({
                        action {
                            if (kind == "recent") account.record(kind, obj("type" to "remove", "key" to entry.text("key")))
                            else account.mark(kind, song, false)
                        }
                    }) { Text(if (kind == "recent") "删除" else "取消") }
                }
            }
            item {
                Row {
                    TextButton({ page-- }, enabled = page > 0) { Text("上一页") }
                    TextButton({ page++ }, enabled = (page + 1) * 20 < list.size) { Text("下一页") }
                    if (kind == "recent" && list.isNotEmpty()) TextButton({ clear = true }) { Text("清空记录") }
                }
            }
        }
        item {
            TextButton(diagnostics) { Text("服务检查与播放事件") }
            Text("关于听见 · DataShare")
            Text("仅供个人非商业使用", style = MaterialTheme.typography.bodySmall)
        }
    }
    if (clear) AlertDialog(onDismissRequest = { clear = false }, title = { Text("清空最近播放？") },
        confirmButton = { TextButton({ clear = false; page = 0; action { account.record("recent", obj("type" to "clear")) } }) { Text("清空") } },
        dismissButton = { TextButton({ clear = false }) { Text("取消") } })
    if (account.recoveryCode.isNotEmpty()) AlertDialog(
        onDismissRequest = {}, title = { Text("保存恢复码") },
        text = { Text("此码用于重置密码，请妥善保存\n\n" + account.recoveryCode) },
        confirmButton = { TextButton(account::dismissRecovery) { Text("已保存") } },
        dismissButton = { TextButton({ copy(account.recoveryCode) }) { Text("复制恢复码") } })
}

@Composable
private fun Diagnostics(engine: MusicEngine, action: (suspend () -> Unit) -> Unit) {
    var status by remember { mutableStateOf("待检查") }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item { Text("服务检查与播放事件", style = MaterialTheme.typography.headlineMedium) }
        item {
            Button({ action { engine.api.request("/api/health"); status = "服务与数据库正常" } }) { Text("检查连接") }
            if (engine.personal.email.isNotBlank()) TextButton({
                action { engine.personal.checkIdentity(); status = "登录有效" }
            }) { Text("检查身份") }
            Text(status)
            Text(engine.current?.title.orEmpty() + " · " + clock(engine.position))
            if (engine.current != null) TextButton(engine::toggle) { Text(if (engine.playing) "暂停" else "继续播放") }
        }
        items(engine.events) { event -> Text(event) }
    }
}
