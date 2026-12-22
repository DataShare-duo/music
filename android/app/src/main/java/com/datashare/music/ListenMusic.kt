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
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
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

private val Paper = Color(0xFFFBF8F3)
private val Rust = Color(0xFF963F26)
private val Ink = Color(0xFF302624)
private val Warm = Color(0xFFF0DFD0)
private val Moods = listOf("华语流行", "抖音热歌", "民谣", "治愈", "轻音乐", "经典华语")

@Composable
fun ListenMusic(engine: MusicEngine, link: Uri?, visible: Boolean, share: (String) -> Unit, handled: () -> Unit) {
    val account = engine.personal
    val ui = rememberCoroutineScope()
    val context = LocalContext.current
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
        query = keyword
        committed = keyword
        page = 1
        songs = emptyList()
        result = JSONObject()
        screen = "search"
        version++
        action { account.record("search", obj("type" to "put", "query" to keyword)) }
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
        loading = songs.isEmpty()
        val path = if (screen == "home") "/home?refill=true" else
            "/search?q=" + Uri.encode(committed) + "&page=$page"
        while (true) {
            try {
                result = engine.api.request(path)
                val list = result.rows("items").map(Song::read)
                songs = if (screen == "home" && version % 2 == 1) list.shuffled() else list
                if (screen == "home") engine.recommendations = list
                error = ""
            } catch (problem: CancellationException) { throw problem }
            catch (problem: Exception) { error = problem.userMessage() }
            loading = false
            delay(if (result.optBoolean("refreshing") || result.optInt("verification_pending") > 0) 3000 else 60000)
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
        if (showQueue) showQueue = false else screen = if (screen == "player") previous else "home"
    }

    MaterialTheme(colorScheme = lightColorScheme(primary = Rust, surface = Paper, background = Paper, onSurface = Ink)) {
        Scaffold(
            containerColor = Paper, snackbarHost = { SnackbarHost(snack) },
            bottomBar = {
                if (screen != "player" && engine.current != null) {
                    Surface(tonalElevation = 5.dp, modifier = Modifier.navigationBarsPadding()) {
                        Column(Modifier.fillMaxWidth().padding(horizontal = 10.dp)) {
                            if (engine.duration > 0) LinearProgressIndicator(
                                progress = { (engine.position.toFloat() / engine.duration).coerceIn(0f, 1f) },
                                modifier = Modifier.fillMaxWidth())
                            Row(Modifier.padding(vertical = 3.dp), verticalAlignment = Alignment.CenterVertically) {
                                Row(Modifier.weight(1f).clickable(onClick = ::openPlayer),
                                    verticalAlignment = Alignment.CenterVertically) {
                                    Cover(checkNotNull(engine.current), 42)
                                    Column(Modifier.padding(start = 8.dp)) {
                                        Text(engine.current?.title.orEmpty(), maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        Text(engine.current?.sourceName.orEmpty(), style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                                TextButton({ engine.step(-1) }) { Text("上一首") }
                                FilledTonalButton(engine::toggle) { Text(if (engine.playing || engine.loading) "暂停" else "播放") }
                                TextButton({ engine.step(1) }) { Text("下一首") }
                            }
                        }
                    }
                }
            }
        ) { padding ->
            Column(Modifier.fillMaxSize().padding(padding).padding(horizontal = 16.dp)) {
                if (screen != "player") {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        TextButton({
                            songs = emptyList(); result = JSONObject(); screen = "home"; version++
                        }) { Text("听见", fontSize = 24.sp) }
                        Spacer(Modifier.weight(1f))
                        TextButton({ screen = "search"; songs = emptyList(); result = JSONObject(); version++ }) {
                            Text("搜索")
                        }
                        TextButton({ screen = "mine" }) { Text("我的") }
                    }
                }
                when (screen) {
                    "home", "search" -> LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (screen == "home") {
                            item {
                                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp))
                                    .background(Brush.linearGradient(listOf(Rust, Color(0xFFC87553))))
                                    .padding(22.dp)) {
                                    Text("给生活留一点音乐的时间", color = Color.White, fontSize = 28.sp)
                                    Spacer(Modifier.height(12.dp))
                                    FilledTonalButton({ songs.randomOrNull()?.let { engine.play(it, songs) } },
                                        enabled = songs.isNotEmpty()) { Text("随心听一首") }
                                }
                            }
                            item {
                                Moods.chunked(3).forEach { row ->
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        row.forEach { mood ->
                                            AssistChip(onClick = { search(mood) }, label = { Text(mood) })
                                        }
                                    }
                                }
                            }
                            item {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text("发现好音乐", style = MaterialTheme.typography.titleLarge, modifier = Modifier.weight(1f))
                                    TextButton({ version++ }) { Text("换一批") }
                                    TextButton({ share(BuildConfig.MUSIC_ORIGIN) }) { Text("分享首页") }
                                }
                            }
                        } else {
                            item {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    OutlinedTextField(query, { query = it.take(100) }, Modifier.weight(1f),
                                        label = { Text("歌名或歌手") }, singleLine = true)
                                    TextButton({ search(query) }) { Text("搜索") }
                                }
                            }
                            val history = account.history("search")
                            if (history.isNotEmpty()) {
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
                            val progress = result.rows("search_sources")
                            if (progress.isNotEmpty()) item {
                                Text(progress.joinToString("  ") {
                                    it.text("name") + when (it.text("status")) {
                                        "pending" -> "验证中"
                                        "error" -> "暂不可用"
                                        else -> " " + it.optInt("count")
                                    }
                                }, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        if (loading || result.optInt("verification_pending") > 0) item {
                            LinearProgressIndicator(Modifier.fillMaxWidth())
                            if (result.optInt("verification_pending") > 0) Text("正在验证完整版音源")
                        }
                        if (error.isNotBlank()) item { Text(error, color = Rust); TextButton({ version++ }) { Text("重试") } }
                        items(songs, key = { it.id }) { song ->
                            SongRow(song, engine.current?.key == song.key) {
                                if (engine.current?.key == song.key) engine.toggle() else engine.play(song, songs)
                            }
                        }
                        if (screen == "search" && committed.isNotBlank()) item {
                            if (songs.isEmpty() && !loading) Text(result.text("message").ifBlank { "暂无已验证歌曲" })
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceAround,
                                verticalAlignment = Alignment.CenterVertically) {
                                TextButton({ page--; songs = emptyList() }, enabled = page > 1 && !loading) { Text("上一页") }
                                Text("第 $page 页")
                                TextButton({ page++; songs = emptyList() }, enabled = result.optBoolean("has_more") && !loading) { Text("下一页") }
                            }
                        }
                        if (screen == "home") item { Text("作者 · DataShare", color = Rust) }
                    }
                    "mine" -> AccountScreen(engine, { screen = "diagnostics" }, ::action,
                        { value -> copy(value) }) { song, list -> engine.play(song, list) }
                    "diagnostics" -> Diagnostics(engine, ::action)
                    "player" -> engine.current?.let { song ->
                        FullPlayer(engine, song, { screen = previous }, { showQueue = true },
                            { toggleMark("favorite", song) }, { toggleMark("like", song) }, { share(song.share()) },
                            { copy(song.share()) })
                    }
                    "share" -> shared?.let { song ->
                        Cover(song, 150)
                        Text(song.title, style = MaterialTheme.typography.headlineMedium)
                        Text(song.artist)
                        Button({ engine.play(song, listOf(song)) }) { Text("验证并播放") }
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
                        SongRow(song, song.key == engine.current?.key) {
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
private fun Cover(song: Song, size: Int) {
    Box(Modifier.size(size.dp).clip(RoundedCornerShape(10.dp)).background(Warm), contentAlignment = Alignment.Center) {
        Text("♪", color = Rust, fontSize = (size / 3).sp)
        if (song.cover.isNotEmpty()) AsyncImage(song.cover, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
    }
}

@Composable
private fun SongRow(song: Song, selected: Boolean, play: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp))
        .background(if (selected) Warm else Color.Transparent).clickable(onClick = play).padding(6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Cover(song, 46)
        Column(Modifier.weight(1f).padding(horizontal = 10.dp)) {
            Text(song.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(song.artist + " · " + song.sourceName, style = MaterialTheme.typography.bodySmall, maxLines = 1)
        }
        Text(if (selected) "♫" else "▶", color = Rust)
    }
}

@Composable
private fun FullPlayer(engine: MusicEngine, song: Song, close: () -> Unit, queue: () -> Unit,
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
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            TextButton(close) { Text("收起") }
            TextButton(share) { Text("分享") }
        }
        if (showLyrics) {
            LazyColumn(Modifier.weight(1f).fillMaxWidth().padding(12.dp), state = lyricsState,
                verticalArrangement = Arrangement.spacedBy(15.dp)) {
                if (engine.lyrics.isEmpty()) item { Text(engine.lyricMessage) }
                itemsIndexed(engine.lyrics) { index, line ->
                    Text(line.text, color = if (active == index) Rust else Ink,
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
            if (!showLyrics) Cover(song, 200)
            Text(song.title, fontSize = 25.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(song.artist + " · " + song.sourceName)
            if (!showLyrics && active >= 0) {
                Text(engine.lyrics[active].text, color = Rust, maxLines = 1)
                engine.lyrics.getOrNull(active + 1)?.let { Text(it.text, maxLines = 1) }
            }
            Text("上划下一首 · 下划上一首", style = MaterialTheme.typography.bodySmall)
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
        Text(clock(engine.position) + "  /  " + clock(engine.duration))
        if (engine.message.isNotBlank()) Text(engine.message, color = Rust)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceAround, verticalAlignment = Alignment.CenterVertically) {
            TextButton({ showLyrics = !showLyrics }) { Text(if (showLyrics) "封面" else "歌词") }
            FilledTonalButton(engine::toggle) { Text(if (engine.playing || engine.loading) "暂停" else "播放") }
            TextButton(queue) { Text("此刻歌单") }
        }
    }
}

private fun clock(ms: Long): String = "%d:%02d".format(ms / 60000, ms / 1000 % 60)

@Composable
private fun AccountScreen(engine: MusicEngine, diagnostics: () -> Unit, action: (suspend () -> Unit) -> Unit,
                          copy: (String) -> Unit, play: (Song, List<Song>) -> Unit) {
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
                    Box(Modifier.weight(1f)) { SongRow(song, false) { play(song, available) } }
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
