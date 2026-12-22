package com.datashare.music

import android.app.Application
import android.net.Uri
import androidx.annotation.OptIn
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject

class MusicApplication : Application() {
    lateinit var engine: MusicEngine
        private set
    override fun onCreate() {
        super.onCreate()
        engine = MusicEngine(this)
    }
}

data class Lyric(val time: Long, val text: String)

@OptIn(UnstableApi::class)
class MusicEngine(application: Application) : Player.Listener {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    val api = MusicApi()
    val personal = PersonalSpace(application, api)
    var current by mutableStateOf<Song?>(null)
        private set
    var queue by mutableStateOf(emptyList<Song>())
        private set
    var session by mutableStateOf<JSONObject?>(null)
        private set
    var lyrics by mutableStateOf(emptyList<Lyric>())
        private set
    var lyricMessage by mutableStateOf("")
        private set
    var events by mutableStateOf(emptyList<String>())
        private set
    var loading by mutableStateOf(false)
        private set
    var playing by mutableStateOf(false)
        private set
    var position by mutableLongStateOf(0)
        private set
    var duration by mutableLongStateOf(0)
        private set
    var message by mutableStateOf("")
        private set
    private var player: ExoPlayer? = null
    private var generation = 0
    private var work: Job? = null
    private var tick: Job? = null
    private var acknowledged = ""
    private var wanted = false
    private var resumeAt = 0L
    var recommendations = emptyList<Song>()

    fun attach(player: ExoPlayer) {
        this.player = player
        player.addListener(this)
        tick?.cancel()
        tick = scope.launch {
            while (isActive) {
                if (!loading) position = player.currentPosition.coerceAtLeast(0)
                val actual = player.duration
                if (actual > 0 && !loading) duration = actual
                delay(if (player.isPlaying) 240 else 500)
            }
        }
    }

    fun detach(player: ExoPlayer) {
        if (this.player !== player) return
        player.removeListener(this)
        cancel()
        tick?.cancel()
        playing = false
        this.player = null
    }

    private fun log(event: String) {
        events = (listOf(event) + events).take(40)
    }

    private fun cancel() {
        generation++
        work?.cancel()
        loading = false
        wanted = false
    }

    fun pause() {
        if (loading) cancel()
        wanted = false
        player?.pause()
    }

    fun toggle() {
        if (playing || loading) {
            pause()
            return
        }
        val song = current ?: return
        if (player?.mediaItemCount == 0 || player?.playerError != null ||
            player?.playbackState == Player.STATE_ENDED || session == null) {
            play(song, queue, force = true)
        } else {
            wanted = true
            player?.play()
        }
    }

    fun seek(target: Long) {
        if (!loading && duration > 0) player?.seekTo(target.coerceIn(0, duration))
    }

    fun step(direction: Int) {
        val songs = queue
        if (songs.size < 2) {
            message = "此刻歌单只有一首歌"
            return
        }
        val now = songs.indexOfFirst { it.key == current?.key }.coerceAtLeast(0)
        play(songs[(now + direction + songs.size) % songs.size], songs)
    }

    fun play(song: Song, context: List<Song>, force: Boolean = false) {
        if (song.source !in sources) {
            message = "该歌曲的来源已停用"
            return
        }
        if (!force && (playing || loading) && song.key == current?.key) return
        if (player == null) {
            message = "播放器正在连接，请重试"
            return
        }
        cancel()
        wanted = true
        loading = true
        resumeAt = 0
        val ticket = generation
        queue = (context + song).distinctBy { it.key }
        showSong(song)
        work = scope.launch {
            try { prepare(song, ticket) }
            catch (error: CancellationException) { throw error }
            catch (error: Exception) {
                if (ticket == generation) fail(error.userMessage("歌曲暂不可用，请重试"))
            }
        }
    }

    private fun showSong(song: Song) {
        player?.stop()
        player?.clearMediaItems()
        current = song
        session = null
        lyrics = emptyList()
        lyricMessage = "正在获取歌词"
        message = "正在验证完整音源"
        position = 0
        duration = (song.duration * 1000).toLong()
    }

    private suspend fun resolve(song: Song): Song {
        if (song.id > 0) return song
        repeat(7) { attempt ->
            val restored = api.request("/songs/restore", obj(
                "source" to song.source, "source_track_id" to song.trackId, "query_hint" to song.title.take(100)
            ))
            restored.optJSONObject("song")?.let { if (restored.text("status") == "available") return Song.read(it) }
            if (restored.text("status") != "pending" || attempt == 6) {
                throw MusicError(404, "restore_failed", restored.text("message").ifBlank { "歌曲暂不可用" })
            }
            delay(2000)
        }
        error("unreachable")
    }

    private suspend fun prepare(original: Song, ticket: Int) {
        val song = resolve(original)
        val created = api.request("/songs/" + song.id + "/playbacks", obj(
            "client_request_id" to UUID.randomUUID().toString(), "defer_click" to true
        ))
        val ready = awaitAudio(created)
        if (ticket != generation || !wanted) return
        current = song
        applyAudio(song, ready, 0)
        loadLyrics(ready.text("id"), ticket)
    }

    private suspend fun awaitAudio(initial: JSONObject): JSONObject {
        var value = initial
        repeat(22) {
            if (value.text("audio_url").startsWith("https://") && value.text("state") in setOf("ready", "playing")) return value
            val problem = value.optJSONObject("error")
            if (problem != null || value.text("state") in setOf("failed", "expired", "unavailable")) {
                throw MusicError(422, problem?.text("code").orEmpty(),
                    problem?.text("message")?.ifBlank { "直连音源暂不可用" } ?: "直连音源暂不可用")
            }
            delay(1350)
            value = api.request("/playbacks/" + initial.text("id"))
        }
        throw MusicError(408, "audio_timeout", "解析音源超时，请重试")
    }

    private fun applyAudio(song: Song, ready: JSONObject, resume: Long) {
        val exo = checkNotNull(player)
        session = ready
        acknowledged = if (resume > 0 || ready.optInt("refresh_count") > 0) acknowledged else ""
        val sourceName = ready.text("play_source_name").ifBlank { song.sourceName }
        val metadata = MediaMetadata.Builder().setTitle(song.title).setArtist(song.artist)
            .setAlbumTitle(song.album).apply {
                if (song.cover.isNotBlank()) setArtworkUri(Uri.parse(song.cover))
            }.build()
        val item = MediaItem.Builder().setMediaId(ready.text("id"))
            .setUri(ready.text("audio_url")).setMediaMetadata(metadata).build()
        current = song.copy(actualSource = sourceName)
        loading = false
        message = ""
        log("已准备 · " + song.title + " · " + sourceName)
        exo.setMediaItem(item, resume)
        exo.prepare()
        if (wanted) exo.play()
    }

    private fun loadLyrics(id: String, ticket: Int) = scope.launch {
        try {
            val response = api.request("/playbacks/$id/lyrics")
            if (generation == ticket) {
                lyrics = if (response.text("status") == "plain") {
                    response.text("plain_text").lines().filter(String::isNotBlank).map { Lyric(-1, it) }
                } else {
                    response.rows("lines").map { Lyric(it.optLong("time_ms", -1), it.text("text")) }
                }
                lyricMessage = response.text("message").ifBlank { "暂无歌词" }
            }
        } catch (error: CancellationException) { throw error }
        catch (error: Exception) {
            if (generation == ticket) lyricMessage = error.userMessage("歌词暂不可用")
        }
    }

    override fun onIsPlayingChanged(isPlaying: Boolean) {
        playing = isPlaying
        val id = session?.text("id").orEmpty()
        val song = current
        if (!isPlaying || id.isBlank() || id == acknowledged || song == null) return
        acknowledged = id
        log("开始播放 · " + song.title)
        scope.launch {
            repeat(3) { attempt ->
                try {
                    api.request("/playbacks/$id/started", JSONObject())
                    return@launch
                } catch (error: CancellationException) { throw error }
                catch (error: Exception) {
                    if (attempt < 2) delay(((error as? MusicError)?.retry ?: 2).coerceIn(2, 60) * 1000)
                }
            }
        }
        scope.launch {
            runCatching {
                personal.record("recent", obj("type" to "put", "song" to song.json(),
                    "sourceName" to song.sourceName))
            }
        }
    }

    override fun onPlaybackStateChanged(state: Int) {
        if (state == Player.STATE_ENDED && wanted && !loading) continueDiscovery()
    }

    override fun onPlayWhenReadyChanged(playWhenReady: Boolean, reason: Int) {
        if (!playWhenReady && reason != Player.PLAY_WHEN_READY_CHANGE_REASON_USER_REQUEST) wanted = false
    }

    override fun onPlayerError(error: PlaybackException) {
        val previous = session
        val song = current
        if (loading || previous == null || song == null || previous.optInt("refresh_count") > 0) {
            if (!loading) fail("音源连接失败，请重新播放")
            return
        }
        loading = true
        resumeAt = position
        val ticket = generation
        message = "正在刷新当前音源"
        work = scope.launch {
            try {
                val ready = awaitAudio(api.request(
                    "/playbacks/" + previous.text("id") + "/refresh",
                    obj("expected_version" to previous.optInt("link_version"))
                ))
                if (ticket == generation) applyAudio(song, ready, resumeAt)
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) {
                if (ticket == generation) fail(error.userMessage("音源刷新失败，请重试"))
            }
        }
    }

    private fun continueDiscovery() {
        val last = current?.key
        val ticket = generation
        loading = true
        message = "正在获取推荐歌曲"
        log("播放结束 · 正在从首页推荐续播")
        work = scope.launch {
            val skipped = mutableSetOf<String>()
            try {
                while (ticket == generation && wanted) {
                    val home = api.request("/home?refill=true")
                    if (home.optBoolean("collection_failed")) {
                        fail("暂时无法获取推荐歌曲，请手动重试")
                        return@launch
                    }
                    val fresh = home.rows("items").map(Song::read).ifEmpty { recommendations }
                    val pool = fresh.filter { it.key != last && it.key !in skipped }.shuffled()
                    for (song in pool) {
                        try {
                            queue = fresh
                            showSong(song)
                            prepare(song, ticket)
                            return@launch
                        } catch (error: MusicError) {
                            if (error.status == 429 || error.status == 503 || error.status == 408) throw error
                            skipped.add(song.key)
                        }
                    }
                    delay(home.optLong("retry_after", 4).coerceIn(3, 60) * 1000)
                    if (pool.isEmpty()) skipped.clear()
                }
            } catch (error: CancellationException) { throw error }
            catch (error: Exception) {
                if (ticket == generation) fail(error.userMessage("无法自动续播，请手动重试"))
            }
        }
    }

    private fun fail(text: String) {
        loading = false
        wanted = false
        message = text
        log(text)
    }
}
