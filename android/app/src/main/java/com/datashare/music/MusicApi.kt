package com.datashare.music

import android.content.Context
import android.net.Uri
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.util.Log
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

val cloudSources = mapOf("audius" to "Audius", "fma" to "Free Music Archive")
val sources = setOf("kuwo", "netease", "kugou") + cloudSources.keys

fun obj(vararg entries: Pair<String, Any?>): JSONObject =
    JSONObject().apply { entries.forEach { (key, value) -> put(key, value ?: JSONObject.NULL) } }

fun JSONObject.rows(name: String): List<JSONObject> {
    val array = optJSONArray(name) ?: JSONArray()
    return (0 until array.length()).mapNotNull(array::optJSONObject)
}

fun JSONObject.text(key: String): String = if (isNull(key)) "" else optString(key)

data class Song(
    val id: Long, val source: String, val trackId: String, val title: String,
    val artist: String, val album: String, val cover: String, val duration: Double,
    val actualSource: String
) {
    val key get() = "$source:$trackId"
    val sourceName get() = actualSource.ifEmpty {
        when (source) {
            "kugou" -> "酷狗"
            "netease" -> "网易云"
            "kuwo" -> "酷我"
            else -> cloudSources[source] ?: source
        }
    }

    fun json() = obj(
        "source" to source, "source_track_id" to trackId, "title" to title,
        "artist" to artist, "album" to album, "cover_url" to cover, "duration" to duration
    )

    fun share(): String = Uri.parse(BuildConfig.MUSIC_ORIGIN + "/song").buildUpon()
        .appendQueryParameter("s", source).appendQueryParameter("t", trackId)
        .appendQueryParameter("q", title.take(100)).appendQueryParameter("a", artist.take(200))
        .build().toString()

    companion object {
        fun read(value: JSONObject) = Song(
            value.optLong("id"), value.text("source"), value.text("source_track_id"),
            value.text("title").ifBlank { "未知歌曲" }, value.text("artist").ifBlank { "未知歌手" },
            value.text("album"), value.text("cover_url").takeIf { it.startsWith("https://") } ?: "",
            value.optDouble("duration", 0.0), value.text("play_source_name")
        )
    }
}

class MusicError(val status: Int, val code: String, message: String, val retry: Long = 0) :
    IOException(message)

class MusicApi {
    suspend fun request(path: String, body: JSONObject? = null, token: String? = null): JSONObject =
        withContext(Dispatchers.IO) {
            val root = if (path.startsWith("/api/")) "" else "/api/mobile/v1"
            val connection = URL(BuildConfig.MUSIC_ORIGIN + root + path).openConnection() as HttpURLConnection
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 10_000
            connection.readTimeout = if (path.startsWith("/songs/") && path.endsWith("/playbacks")) 40_000 else 20_000
            connection.setRequestProperty("Accept", "application/json")
            if (token != null) connection.setRequestProperty("Authorization", "Bearer $token")
            try {
                if (body != null) {
                    connection.requestMethod = "POST"
                    connection.doOutput = true
                    connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    connection.outputStream.use { it.write(body.toString().toByteArray()) }
                }
                val status = connection.responseCode
                val stream = if (status in 200..299) connection.inputStream else connection.errorStream
                val raw = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
                val value = runCatching { JSONObject(raw) }.getOrElse { JSONObject() }
                if (status !in 200..299) {
                    val error = value.optJSONObject("error") ?: JSONObject()
                    throw MusicError(status, error.text("code"),
                        error.text("message").ifBlank { "服务暂时不可用，请稍后重试" },
                        connection.getHeaderField("Retry-After")?.toLongOrNull() ?: 0)
                }
                value
            } catch (error: IOException) {
                if (error !is MusicError) Log.w("TingjianMusic", "Network failure: " + error.javaClass.simpleName)
                throw error
            } finally {
                connection.disconnect()
            }
        }
}

data class AccountTokens(val email: String, val access: String, val refresh: String) {
    fun json() = obj("email" to email, "access_token" to access, "refresh_token" to refresh)
    companion object {
        fun read(value: JSONObject) =
            AccountTokens(value.getString("email"), value.getString("access_token"), value.getString("refresh_token"))
    }
}

class TokenStore(context: Context) {
    private val prefs = context.getSharedPreferences("mobile_session", Context.MODE_PRIVATE)
    private val alias = "listen_music_session"

    private fun key(): SecretKey {
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keys.getKey(alias, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
            generateKey()
        }
    }

    suspend fun load(): AccountTokens? = withContext(Dispatchers.IO) {
        val saved = prefs.getString("session", null) ?: return@withContext null
        try {
            val bytes = Base64.decode(saved, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(0, 12)))
            AccountTokens.read(JSONObject(cipher.doFinal(bytes.copyOfRange(12, bytes.size)).decodeToString()))
        } catch (error: Exception) {
            throw MusicError(503, "credential_store", "暂时无法读取本机登录，请稍后重试")
        }
    }

    suspend fun save(tokens: AccountTokens?) = withContext(Dispatchers.IO) {
        try {
            val edit = prefs.edit()
            if (tokens == null) {
                edit.remove("session")
            } else {
                val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                cipher.init(Cipher.ENCRYPT_MODE, key())
                val bytes = cipher.iv + cipher.doFinal(tokens.json().toString().toByteArray())
                edit.putString("session", Base64.encodeToString(bytes, Base64.NO_WRAP))
            }
            check(edit.commit())
        } catch (error: Exception) {
            throw MusicError(503, "credential_store", "无法更新本机登录，请检查设备存储")
        }
    }
}

fun Exception.userMessage(default: String = "连接失败，请稍后重试"): String =
    if (this is MusicError) message ?: default else default
