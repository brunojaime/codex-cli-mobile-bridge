package com.example.codex_mobile_frontend

import android.content.Context
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.util.Log

/**
 * Where Equipo's spoken replies come out outside the call: loudspeaker,
 * earpiece or Bluetooth. The replies play as voice communication (same as the
 * echo-cancelled microphone), so the communication device decides the route;
 * without choosing it Android may pick the earpiece and Bruno does not hear.
 * During a call Telecom routes (car first) and this is not used.
 */
object VoiceAudioRoute {
    private const val TAG = "VoiceAudioRoute"
    @Volatile private var active = false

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
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                val device = am.availableCommunicationDevices.firstOrNull { matches(output, it.type) }
                    ?: am.availableCommunicationDevices.firstOrNull { matches("speaker", it.type) }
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

    /** Equipo closed: the system decides again. */
    fun release(context: Context) {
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
