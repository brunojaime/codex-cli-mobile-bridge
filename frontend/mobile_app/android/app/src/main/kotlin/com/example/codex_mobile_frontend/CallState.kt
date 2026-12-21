package com.example.codex_mobile_frontend

import android.os.Handler
import android.os.Looper
import java.util.concurrent.CopyOnWriteArrayList

/**
 * What the call in progress is doing, as the Dart conversation reports it:
 * shown by the phone call screen and the Android Auto screen. Listeners run on
 * the main thread.
 */
object CallState {
    @Volatile var active: Boolean = false
        private set
    @Volatile var roleId: String? = null
        private set
    @Volatile var roleLabel: String = ""
        private set
    @Volatile var status: String = "Conectando…"
        private set
    /** What Bruno said (live while talking) and the role's last answer. */
    @Volatile var heard: String? = null
        private set
    @Volatile var reply: String? = null
        private set
    @Volatile var muted: Boolean = false
        private set
    /** Quick answers the role proposed (tap = say it); empty when none. */
    @Volatile var options: List<String> = emptyList()
        private set

    private val main = Handler(Looper.getMainLooper())
    private val listeners = CopyOnWriteArrayList<() -> Unit>()

    fun addListener(listener: () -> Unit) {
        listeners.add(listener)
    }

    fun removeListener(listener: () -> Unit) {
        listeners.remove(listener)
    }

    fun started(id: String, label: String) {
        active = true
        roleId = id
        roleLabel = label
        status = "Conectando…"
        heard = null
        reply = null
        muted = false
        options = emptyList()
        changed()
    }

    fun role(id: String, label: String) {
        roleId = id
        roleLabel = label
        changed()
    }

    /** From Dart («state»): status, heard, reply, muted, role. */
    fun update(values: Map<*, *>) {
        (values["status"] as? String)?.let { status = it }
        heard = (values["heard"] as? String)?.takeIf { it.isNotBlank() }
        reply = (values["reply"] as? String)?.takeIf { it.isNotBlank() }
        (values["muted"] as? Boolean)?.let { muted = it }
        val label = values["role"] as? String
        if (!label.isNullOrBlank()) roleLabel = label
        (values["role_id"] as? String)?.let { roleId = it }
        options = (values["options"] as? String)
            ?.split("\n")
            ?.map { it.trim() }
            ?.filter { it.isNotEmpty() }
            ?: emptyList()
        changed()
    }

    fun ended() {
        if (!active) return
        active = false
        roleId = null
        options = emptyList()
        changed()
    }

    private fun changed() {
        main.post { listeners.forEach { it() } }
    }
}
