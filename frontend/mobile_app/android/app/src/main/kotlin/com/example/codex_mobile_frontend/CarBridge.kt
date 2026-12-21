package com.example.codex_mobile_frontend

import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** One role of the team, as the Bridge lists it in /voice/roles. */
data class CarRole(val id: String, val name: String, val pending: Int)

/**
 * Shared pieces of the Android Auto integration: the Bridge the app uses for
 * the voice mode (saved by the Flutter side) and the roles with their pending
 * results. Everything else (the conversation itself) lives in Dart.
 */
object CarBridge {
    const val DEFAULT_ROLE = "encargado"

    /** The four roles, used for shortcuts and when the Bridge cannot be reached. */
    val KNOWN_ROLES = listOf(
        CarRole("encargado", "Encargado", 0),
        CarRole("vendedora", "Vendedora", 0),
        CarRole("tesorero", "Tesorero", 0),
        CarRole("ingeniera", "Ingeniera", 0),
    )

    /** Saved by Dart (shared_preferences) whenever a Bridge with voice mode answers. */
    fun bridgeUrl(context: Context): String? {
        val prefs = context.getSharedPreferences("FlutterSharedPreferences", Context.MODE_PRIVATE)
        val value = prefs.getString("flutter.car.voice_bridge_url", null)?.trim()?.trimEnd('/')
        return if (value.isNullOrEmpty()) null else value
    }

    fun roleLabel(roleId: String?): String =
        KNOWN_ROLES.firstOrNull { it.id == roleId }?.name
            ?: roleId?.replaceFirstChar { it.uppercase() }
            ?: "Encargado"

    /** Roles with their pending results. Blocking: call off the main thread. */
    fun fetchRoles(bridge: String): List<CarRole> {
        val roles = JSONArray(get("$bridge/voice/roles"))
        val pending = try {
            JSONObject(get("$bridge/voice/results")).optJSONObject("pending_by_role")
        } catch (_: Exception) {
            null // Older Bridges without results: the list still works.
        }
        return (0 until roles.length()).map { index ->
            val role = roles.getJSONObject(index)
            val id = role.getString("id")
            CarRole(id, role.optString("name", roleLabel(id)), pending?.optInt(id, 0) ?: 0)
        }
    }

    private fun get(url: String): String {
        val connection = URL(url).openConnection() as HttpURLConnection
        connection.connectTimeout = 5000
        connection.readTimeout = 8000
        try {
            if (connection.responseCode !in 200..299) {
                throw IllegalStateException("HTTP ${connection.responseCode}")
            }
            return connection.inputStream.bufferedReader().use { it.readText() }
        } finally {
            connection.disconnect()
        }
    }

    /** Starts the call with a role (from the phone, the car screen or a shortcut). */
    fun startCall(context: Context, roleId: String?, roleLabel: String?, showScreen: Boolean = false) {
        val role = roleId ?: DEFAULT_ROLE
        val intent = Intent(context, CarCallService::class.java)
            .setAction(CarCallService.ACTION_START)
            .putExtra(CarCallService.EXTRA_ROLE_ID, role)
            .putExtra(CarCallService.EXTRA_ROLE_LABEL, roleLabel ?: roleLabel(role))
            .putExtra(CarCallService.EXTRA_SHOW_SCREEN, showScreen)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            ContextCompat.startForegroundService(context, intent)
        } else {
            context.startService(intent)
        }
    }
}
