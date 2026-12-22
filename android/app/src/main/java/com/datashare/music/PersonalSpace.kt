package com.datashare.music

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

class PersonalSpace(context: Context, private val api: MusicApi) {
    private val store = TokenStore(context)
    private val lock = Mutex()
    private var restored = false
    private var tokens: AccountTokens? = null
    var email by mutableStateOf("")
        private set
    var profile by mutableStateOf(JSONObject())
        private set
    var avatar by mutableStateOf("")
        private set
    var recoveryCode by mutableStateOf("")
        private set
    var registration by mutableStateOf("")
        private set
    var pendingEmail by mutableStateOf("")
        private set

    fun dismissRecovery() { recoveryCode = "" }
    fun cancelRegistration() { registration = ""; pendingEmail = "" }

    private suspend fun keep(value: JSONObject) {
        val next = AccountTokens.read(value)
        store.save(next)
        tokens = next
        restored = true
        email = next.email
    }

    suspend fun register(email: String, password: String) = lock.withLock {
        val value = api.request("/auth/register", obj("email" to email, "password" to password))
        registration = value.getString("registration_id")
        pendingEmail = value.getString("email")
    }

    suspend fun verify(code: String) = lock.withLock {
        val value = api.request("/auth/verify", obj(
            "email" to pendingEmail, "registration_id" to registration, "code" to code
        ))
        establish(value)
    }

    suspend fun login(email: String, password: String, recovery: String? = null) = lock.withLock {
        val body = obj("email" to email, "password" to password)
        if (recovery != null) body.put("recovery_code", recovery)
        establish(api.request(if (recovery == null) "/auth/login" else "/auth/recover", body))
    }

    private suspend fun establish(value: JSONObject) {
        keep(value)
        profile = JSONObject()
        avatar = ""
        recoveryCode = value.text("recovery_code")
        cancelRegistration()
    }

    private suspend fun forget() = withContext(NonCancellable) {
        store.save(null)
        tokens = null
        restored = true
        email = ""
        profile = JSONObject()
        avatar = ""
        recoveryCode = ""
    }

    private suspend fun authorized(path: String, body: JSONObject? = null): JSONObject {
        val current = tokens ?: throw MusicError(401, "signed_out", "请登录个人空间")
        return try {
            api.request(path, body, current.access)
        } catch (error: MusicError) {
            if (error.code != "invalid_session") throw error
            try {
                keep(api.request("/auth/resume", obj("refresh_token" to current.refresh)))
            } catch (refreshError: MusicError) {
                if (refreshError.code == "invalid_session") forget()
                throw refreshError
            }
            api.request(path, body, checkNotNull(tokens).access)
        }
    }

    suspend fun logout() = lock.withLock {
        val current = tokens
        forget()
        if (current == null) return@withLock
        try {
            api.request("/auth/revoke", obj("refresh_token" to current.refresh))
        } catch (error: CancellationException) {
            throw error
        } catch (error: Exception) {
            throw MusicError(503, "revoke_failed", "已退出本机，云端暂时无法撤销本次会话")
        }
    }

    suspend fun checkIdentity(): String = lock.withLock {
        authorized("/auth/me").text("email")
    }

    private suspend fun personal(action: String, data: JSONObject = JSONObject()): JSONObject {
        val result = authorized("/personal", obj("action" to action, "data" to data)).getJSONObject("data")
        profile = result
        return result
    }

    suspend fun load() = lock.withLock {
        if (!restored) {
            tokens = store.load()
            email = tokens?.email.orEmpty()
            restored = true
        }
        if (tokens != null) avatar = personal("avatar.get").text("avatar")
    }

    suspend fun setAvatar(mime: String, image: String) = lock.withLock {
        personal("avatar.set", obj("mime" to mime, "base64" to image))
        avatar = "data:$mime;base64,$image"
    }

    fun isMarked(kind: String, song: Song) = profile.rows(kind).any { it.text("key") == song.key }
    fun history(kind: String) = profile.optJSONObject(kind)?.rows("items").orEmpty()

    suspend fun mark(kind: String, song: Song, enabled: Boolean) = lock.withLock {
        personal("mark.set", obj("kind" to kind, "song" to song.json(), "value" to enabled,
            "opId" to UUID.randomUUID().toString()))
    }

    suspend fun record(kind: String, values: JSONObject) = lock.withLock {
        if (tokens == null) return@withLock
        val state = profile.optJSONObject(kind) ?: personal("profile.get").optJSONObject(kind)
        values.put("id", UUID.randomUUID().toString())
        values.put("at", System.currentTimeMillis())
        val result = personal("history.sync", obj(
            "kind" to kind, "epoch" to (state?.optInt("epoch") ?: 0),
            "ops" to JSONArray().put(values)
        ))
        if (result.optBoolean("conflict") && values.text("type") != "put") {
            throw MusicError(409, "history_updated", "另一设备已更新历史，请重试")
        }
    }
}
