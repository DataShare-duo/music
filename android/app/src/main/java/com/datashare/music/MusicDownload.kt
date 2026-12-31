package com.datashare.music

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val DownloadPath = "/api/song-downloads"

internal class SongDownloads(val busy: Boolean, val start: (Song) -> Unit)

private suspend fun prepareDownload(song: Song, staging: File): Intent = withContext(Dispatchers.IO) {
    val path = "$DownloadPath/${Uri.encode(song.source)}/${Uri.encode(song.trackId)}"
    val info = MusicApi().request("$path/info")
    val name = info.getString("file_name")
    val media = info.getString("media_type")
    val size = info.getLong("size")
    check(name.isNotBlank() && media.startsWith("audio/") && size > 0)
    val connection = URL(BuildConfig.MUSIC_ORIGIN + path).openConnection() as HttpURLConnection
    connection.instanceFollowRedirects = false
    connection.connectTimeout = 10_000
    connection.readTimeout = 20_000
    connection.setRequestProperty("Accept-Encoding", "identity")
    try {
        if (connection.responseCode != 200 || connection.getHeaderFieldLong("Content-Length", -1) != size ||
            !connection.contentType.orEmpty().startsWith("audio/")) {
            throw IOException("下载响应已变更")
        }
        var copied = 0L
        connection.inputStream.use { input ->
            staging.outputStream().buffered().use { output ->
                val buffer = ByteArray(65536)
                while (true) {
                    ensureActive()
                    val count = input.read(buffer)
                    if (count == -1) break
                    copied += count
                    if (copied > size) throw IOException("音频文件大小与下载信息不符")
                    output.write(buffer, 0, count)
                }
            }
        }
        if (copied != size) throw IOException("音频文件未下载完整")
    } finally {
        connection.disconnect()
    }
    Intent(Intent.ACTION_CREATE_DOCUMENT)
        .addCategory(Intent.CATEGORY_OPENABLE)
        .setType(media)
        .putExtra(Intent.EXTRA_TITLE, name)
}

@Composable
internal fun rememberSongDownloads(notify: (String) -> Unit): SongDownloads {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current.applicationContext
    var stagingName by rememberSaveable { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val stage = stagingName?.let { File(context.cacheDir, it) } ?: return@rememberLauncherForActivityResult
        stagingName = null
        busy = true
        scope.launch {
            try {
                val target = result.data?.data?.takeIf { result.resultCode == Activity.RESULT_OK } ?: return@launch
                withContext(Dispatchers.IO) {
                    try {
                        stage.inputStream().use { input ->
                            val output = context.contentResolver.openOutputStream(target, "wt")
                                ?: throw IOException("无法打开保存位置")
                            output.use { input.copyTo(it) }
                        }
                    } catch (error: Exception) {
                        runCatching { DocumentsContract.deleteDocument(context.contentResolver, target) }
                        throw error
                    }
                }
                notify("歌曲已保存")
            } catch (error: CancellationException) { throw error }
            catch (_: Exception) { notify("无法保存文件，请重试") }
            finally {
                stage.delete()
                busy = false
            }
        }
    }
    return SongDownloads(busy || stagingName != null) { song ->
        if (!busy && stagingName == null) {
            busy = true
            scope.launch {
                val stage = File(context.cacheDir, "song-download-${UUID.randomUUID()}.tmp")
                try {
                    notify("正在下载 · " + song.title)
                    val intent = prepareDownload(song, stage)
                    stagingName = stage.name
                    picker.launch(intent)
                } catch (error: CancellationException) {
                    stage.delete()
                    throw error
                } catch (error: Exception) {
                    stagingName = null
                    stage.delete()
                    notify(error.userMessage("无法下载歌曲，请稍后重试"))
                } finally {
                    busy = false
                }
            }
        }
    }
}

@Composable
internal fun SongDownloadButton(song: Song, downloads: SongDownloads) {
    IconButton({ downloads.start(song) }, enabled = !downloads.busy) {
        Icon(painterResource(R.drawable.ic_download), "下载 " + song.title)
    }
}

internal suspend fun downloadableSongs(page: Int) = MusicApi().request("$DownloadPath?page=$page")
