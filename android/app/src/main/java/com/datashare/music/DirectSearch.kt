package com.datashare.music

import android.net.Uri
import android.text.Html
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.runInterruptible
import org.json.JSONArray
import org.json.JSONObject

private const val searchPageSize = 4
private val trackIdPattern = Regex("[A-Za-z0-9_-]{1,100}")
private val searchNames = mapOf("kuwo" to "酷我", "netease" to "网易云", "kugou" to "酷狗")

private data class SourcePage(val songs: List<Song>, val hasMore: Boolean)

suspend fun searchOnDevice(keyword: String, page: Int, api: MusicApi): JSONObject = coroutineScope {
    val cloud = async {
        val path = "/search?" + params("q" to keyword, "page" to page, "source" to cloudSources.keys.joinToString(","))
        try {
            var result = api.request(path)
            repeat(8) {
                if (!result.optBoolean("refreshing")) return@async result
                delay(850)
                result = api.request(path)
            }
            result
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            JSONObject()
        }
    }
    val directPages = searchNames.keys.map { source ->
        async {
            val result = try {
                runInterruptible(Dispatchers.IO) { searchSource(source, keyword, page) }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                null
            }
            source to result
        }
    }.awaitAll()
    val remote = cloud.await()
    val remoteTracks = remote.rows("items").map(Song::read).groupBy(Song::source)
    val remoteStatus = remote.rows("search_sources").associateBy { it.text("source") }
    val pages = directPages + cloudSources.keys.map { source ->
        val tracks = remoteTracks[source].orEmpty()
        val status = remoteStatus[source]?.text("status")
        source to if (status == "ok" || tracks.isNotEmpty()) SourcePage(tracks, remote.optBoolean("has_more")) else null
    }
    val items = buildList {
        repeat(searchPageSize) { index ->
            pages.forEach { (_, result) -> result?.songs?.getOrNull(index)?.let(::add) }
        }
    }
    val progress = pages.map { (source, result) ->
        obj("name" to (searchNames[source] ?: cloudSources.getValue(source)),
            "status" to (remoteStatus[source]?.text("status") ?: if (result == null) "error" else "ok"),
            "count" to (result?.songs?.size ?: 0))
    }
    obj("items" to JSONArray(items.map(Song::json)), "search_sources" to JSONArray(progress),
        "has_more" to (page < 100 && pages.any { (_, result) -> result?.hasMore == true }),
        "collection_failed" to pages.all { (_, result) -> result == null })
}

private fun params(vararg values: Pair<String, Any>): String = Uri.Builder().apply {
    values.forEach { (key, value) -> appendQueryParameter(key, value.toString()) }
}.build().encodedQuery.orEmpty()

private fun searchSource(source: String, keyword: String, page: Int): SourcePage {
    val data = when (source) {
        "kuwo" -> searchRequest("https://www.kuwo.cn/search/searchMusicBykeyWord?" + params(
            "vipver" to 1, "client" to "kt", "ft" to "music", "cluster" to 0, "strategy" to 2012,
            "encoding" to "utf8", "rformat" to "json", "mobi" to 1, "issubtitle" to 1,
            "show_copyright_off" to 1, "pn" to page - 1, "rn" to searchPageSize, "all" to keyword))
        "netease" -> searchRequest("https://music.163.com/api/cloudsearch/pc", params(
            "s" to keyword, "type" to 1, "limit" to searchPageSize, "offset" to (page - 1) * searchPageSize))
        "kugou" -> searchRequest("https://songsearch.kugou.com/song_search_v2?" + params(
            "format" to "json", "keyword" to keyword, "platform" to "WebFilter",
            "page" to page, "pagesize" to searchPageSize))
        else -> error("Unsupported source")
    }
    val rows = when (source) {
        "kuwo" -> data.optJSONArray("abslist") ?: emptyResults(data.optInt("TOTAL", -1))
        "netease" -> {
            check(data.optInt("code") == 200)
            val result = data.getJSONObject("result")
            result.optJSONArray("songs") ?: emptyResults(result.optInt("songCount", -1))
        }
        else -> {
            check(data.optInt("status") == 1)
            data.getJSONObject("data").getJSONArray("lists")
        }
    }
    val songs = (0 until minOf(rows.length(), searchPageSize)).mapNotNull { index ->
        rows.optJSONObject(index)?.let { readTrack(source, it) }
    }.distinctBy(Song::key)
    return SourcePage(songs, rows.length() >= searchPageSize)
}

private fun emptyResults(total: Int): JSONArray {
    check(total == 0)
    return JSONArray()
}

private fun readTrack(source: String, row: JSONObject): Song? {
    val album = row.optJSONObject("al") ?: row.optJSONObject("album") ?: JSONObject()
    val (id, title, artist) = when (source) {
        "kuwo" -> Triple(row.firstText("MUSICRID", "musicrid").removePrefix("MUSIC_"),
            row.firstText("SONGNAME", "NAME", "name"), row.text("ARTIST"))
        "netease" -> Triple(row.text("id"), row.text("name"),
            (row.rows("ar").ifEmpty { row.rows("artists") }).joinToString(", ") { it.text("name") })
        else -> Triple(row.firstText("FileHash", "HQFileHash", "Hash"),
            row.firstText("SongName", "OriSongName"), row.text("SingerName"))
    }
    val name = plainText(title)
    if (!trackIdPattern.matches(id) || name.isBlank()) return null
    val albumName = when (source) {
        "kuwo" -> row.text("ALBUM")
        "netease" -> album.text("name")
        else -> row.text("AlbumName")
    }
    val artwork = when (source) {
        "kuwo" -> row.firstText("hts_MVPIC", "albumpic")
        "netease" -> album.text("picUrl")
        else -> row.optJSONObject("trans_param")?.text("union_cover").orEmpty().replace("{size}", "300")
    }
    val duration = when (source) {
        "kuwo" -> row.text("DURATION").toDoubleOrNull()
        "netease" -> row.firstText("dt", "duration").toDoubleOrNull()?.div(1000)
        else -> row.firstText("Duration", "ResDuration").toDoubleOrNull()
    }
    return Song(0, source, id, name, plainText(artist).ifBlank { "未知歌手" }, plainText(albumName),
        artwork.takeIf { it.startsWith("https://") }.orEmpty(),
        duration?.takeIf { it.isFinite() && it > 0 } ?: 0.0, "")
}

private fun JSONObject.firstText(vararg keys: String): String =
    keys.firstNotNullOfOrNull { text(it).takeIf(String::isNotBlank) }.orEmpty()

private fun plainText(value: String): String = Html.fromHtml(value, Html.FROM_HTML_MODE_LEGACY).toString().trim()

private fun searchRequest(endpoint: String, form: String? = null): JSONObject {
    val connection = URL(endpoint).openConnection() as HttpURLConnection
    connection.instanceFollowRedirects = false
    connection.connectTimeout = 7_000
    connection.readTimeout = 7_000
    connection.setRequestProperty("Accept", "application/json")
    try {
        if (form != null) {
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
            connection.outputStream.use { it.write(form.toByteArray(Charsets.UTF_8)) }
        }
        if (connection.responseCode != 200) throw IOException("Music search unavailable")
        return connection.inputStream.bufferedReader(Charsets.UTF_8).use { JSONObject(it.readText()) }
    } finally {
        connection.disconnect()
    }
}
