package com.example.codex_mobile_frontend

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioTrack
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.annotation.RequiresApi

/**
 * Where Equipo's spoken replies come out outside the call: loudspeaker,
 * earpiece or Bluetooth. The replies play as voice communication (same as the
 * echo-cancelled microphone), so the communication device decides the route;
 * without choosing it Android may pick the earpiece and Bruno does not hear.
 * During a call Telecom routes (car first) and this is not used.
 *
 * Android only honours the choice while it believes the app plays or records:
 * 6 s after that it drops the communication mode and, 6 s later, the device
 * (back to the earpiece). audioplayers starts MediaPlayer by setting its speed,
 * which never reports «started», so with the microphone off a long reply moved
 * to the earpiece halfway. [hold] keeps the choice for as long as a reply
 * plays: a silent voice track the system does see, and the route set again if
 * it was lost before the reply or the system changes it meanwhile.
 */
object VoiceAudioRoute {
    private const val TAG = "VoiceAudioRoute"
    private const val HOLD_WAIT_MS = 400L
    private const val HOLD_WAIT_BLUETOOTH_MS = 1500L
    private const val RECOVER_WINDOW_MS = 10_000L
    private const val RECOVER_MAX = 3

    @Volatile private var active = false
    private var chosen: String? = null
    private var silence: AudioTrack? = null
    private var stopWatching: (() -> Unit)? = null
    private val recovered = ArrayDeque<Long>()
    private val main = Handler(Looper.getMainLooper())

    private fun manager(context: Context) =
        context.getSystemService(Context.AUDIO_SERVICE) as AudioManager

    fun earpieceAvailable(context: Context): Boolean {
        val am = manager(context)
        return am.getDevices(AudioManager.GET_DEVICES_OUTPUTS)
            .any { it.type == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE }
    }

    private fun matches(output: String, type: Int): Boolean = when (output) {
        "earpiece" -> type == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE
        "bluetooth" -> type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
            (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && type == AudioDeviceInfo.TYPE_BLE_HEADSET)
        else -> type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER
    }

    /** Route to [output] («speaker», «earpiece», «bluetooth»). */
    fun apply(context: Context, output: String): Boolean {
        if (CarCallService.activeRoleId != null) return false // The call routes itself.
        val am = manager(context)
        return try {
            am.mode = AudioManager.MODE_IN_COMMUNICATION
            active = true
            chosen = output
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val device = target(am, output)
                device != null && am.setCommunicationDevice(device)
            } else {
                @Suppress("DEPRECATION")
                when (output) {
                    "bluetooth" -> {
                        am.isSpeakerphoneOn = false
                        am.startBluetoothSco()
                        am.isBluetoothScoOn = true
                    }
                    "earpiece" -> {
                        am.stopBluetoothSco()
                        am.isBluetoothScoOn = false
                        am.isSpeakerphoneOn = false
                    }
                    else -> {
                        am.stopBluetoothSco()
                        am.isBluetoothScoOn = false
                        am.isSpeakerphoneOn = true
                    }
                }
                true
            }
        } catch (error: Exception) {
            Log.w(TAG, "Cannot route audio to $output", error)
            false
        }
    }

    @RequiresApi(Build.VERSION_CODES.S)
    private fun target(am: AudioManager, output: String): AudioDeviceInfo? =
        am.availableCommunicationDevices.firstOrNull { matches(output, it.type) }
            ?: am.availableCommunicationDevices.firstOrNull { matches("speaker", it.type) }

    /** The replies would sound where Bruno chose, right now. */
    private fun routed(am: AudioManager, output: String): Boolean {
        if (am.mode != AudioManager.MODE_IN_COMMUNICATION) return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val device = target(am, output) ?: return true // Nothing to choose from.
            return am.communicationDevice?.id == device.id
        }
        @Suppress("DEPRECATION")
        return am.isSpeakerphoneOn == (output == "speaker")
    }

    /** A phone call (or another app's) owns the audio: do not fight it. */
    private fun othersCall(am: AudioManager) =
        am.mode != AudioManager.MODE_NORMAL && am.mode != AudioManager.MODE_IN_COMMUNICATION

    /**
     * A reply is about to play: make sure it goes to the chosen output and keep
     * it there until [unhold]. [ready] runs once routed (or after a short wait:
     * the reply is never held back). Repeating it costs nothing.
     */
    fun hold(context: Context, ready: () -> Unit) {
        val output = chosen
        val am = manager(context)
        if (output == null || CarCallService.activeRoleId != null || othersCall(am)) {
            ready()
            return
        }
        startSilence()
        watch(context.applicationContext, am)
        if (routed(am, output)) {
            ready()
            return
        }
        Log.i(TAG, "Route lost before the reply: back to $output")
        apply(context, output)
        val wait = if (output == "bluetooth") HOLD_WAIT_BLUETOOTH_MS else HOLD_WAIT_MS
        val until = SystemClock.uptimeMillis() + wait
        val check = object : Runnable {
            override fun run() {
                val now = chosen
                if (now == null || routed(am, now) || SystemClock.uptimeMillis() >= until) {
                    ready()
                } else {
                    main.postDelayed(this, 20)
                }
            }
        }
        main.post(check)
    }

    /** The reply ended: the system may rest; the next [hold] sets it again. */
    fun unhold() {
        stopWatching?.invoke()
        stopWatching = null
        silence?.let { track ->
            silence = null
            runCatching { track.stop() }
            track.release()
        }
    }

    private fun startSilence() {
        if (silence != null) return
        try {
            val rate = 16000
            val samples = ShortArray(rate / 2)
            val track = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build(),
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(rate)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build(),
                )
                .setTransferMode(AudioTrack.MODE_STATIC)
                .setBufferSizeInBytes(samples.size * 2)
                .build()
            silence = track
            track.write(samples, 0, samples.size)
            track.setLoopPoints(0, samples.size, -1)
            track.play()
        } catch (error: Exception) {
            Log.w(TAG, "Cannot keep the route awake", error)
            silence?.release()
            silence = null
        }
    }

    /** While a reply plays, undo a change the system makes on its own. */
    private fun watch(context: Context, am: AudioManager) {
        if (stopWatching != null || Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return
        val onDevice = AudioManager.OnCommunicationDeviceChangedListener { recover(context, am) }
        val onMode = AudioManager.OnModeChangedListener { recover(context, am) }
        am.addOnCommunicationDeviceChangedListener(context.mainExecutor, onDevice)
        am.addOnModeChangedListener(context.mainExecutor, onMode)
        stopWatching = {
            am.removeOnCommunicationDeviceChangedListener(onDevice)
            am.removeOnModeChangedListener(onMode)
        }
    }

    private fun recover(context: Context, am: AudioManager) {
        val output = chosen ?: return
        if (stopWatching == null || CarCallService.activeRoleId != null) return
        if (othersCall(am) || routed(am, output)) return
        // Never a tug of war with something that insists on another route.
        val now = SystemClock.uptimeMillis()
        while (recovered.isNotEmpty() && now - recovered.first() > RECOVER_WINDOW_MS) {
            recovered.removeFirst()
        }
        if (recovered.size >= RECOVER_MAX) return
        recovered.addLast(now)
        Log.i(TAG, "The system changed the route during a reply: back to $output")
        apply(context, output)
    }

    /** Equipo closed: the system decides again. */
    fun release(context: Context) {
        unhold()
        chosen = null
        if (!active) return
        active = false
        if (CarCallService.activeRoleId != null) return
        val am = manager(context)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                am.clearCommunicationDevice()
            } else {
                @Suppress("DEPRECATION")
                run {
                    am.stopBluetoothSco()
                    am.isBluetoothScoOn = false
                    am.isSpeakerphoneOn = false
                }
            }
            am.mode = AudioManager.MODE_NORMAL
        } catch (error: Exception) {
            Log.w(TAG, "Cannot release the audio route", error)
        }
    }
}
