package com.example.codex_mobile_frontend

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Bundle
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat

/**
 * Invisible trampoline for the «Hablar con la Ingeniera» shortcuts (launcher,
 * Assistant): starts the call and closes at once.
 */
class CarCallActivity : Activity() {
    companion object {
        const val EXTRA_ROLE_ID = "role_id"

        /** One shortcut per role: long-press the icon or ask the Assistant. */
        fun publishShortcuts(context: Context) {
            try {
                val shortcuts = CarBridge.KNOWN_ROLES.mapIndexed { index, role ->
                    val intent = Intent(context, CarCallActivity::class.java)
                        .setAction(Intent.ACTION_VIEW)
                        .putExtra(EXTRA_ROLE_ID, role.id)
                    ShortcutInfoCompat.Builder(context, "call-${role.id}")
                        .setShortLabel("Hablar con ${articleFor(role.id)}${role.name}")
                        .setLongLabel("Hablar con ${articleFor(role.id)}${role.name}")
                        .setIcon(IconCompat.createWithResource(context, R.mipmap.ic_launcher))
                        .setIntent(intent)
                        .setRank(index)
                        .build()
                }
                ShortcutManagerCompat.setDynamicShortcuts(context, shortcuts)
            } catch (_: Exception) {
                // Shortcuts are a convenience; never block the app on them.
            }
        }

        private fun articleFor(roleId: String) = if (roleId == "vendedora" || roleId == "ingeniera") "la " else "el "
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val role = intent?.getStringExtra(EXTRA_ROLE_ID)
        CarBridge.startCall(this, role, CarBridge.roleLabel(role))
        finish()
    }
}
