package com.example.codex_mobile_frontend

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.view.WindowManager
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private var audioFocusRequest: AudioFocusRequest? = null
    private var audioFocusChangeListener: AudioManager.OnAudioFocusChangeListener? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        CarCallActivity.publishShortcuts(this)

        // Android Auto: the conversation with a role as a phone call.
        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "codex_mobile_frontend/car_call",
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "startCall" -> {
                    CarBridge.startCall(
                        this,
                        call.argument<String>("role_id"),
                        call.argument<String>("role_label"),
                        // From the phone: the call shows its own screen.
                        showScreen = true,
                    )
                    result.success(true)
                }
                "activeCallRole" -> result.success(CarCallService.activeRoleId)
                else -> result.notImplemented()
            }
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            "codex_mobile_frontend/audio_focus",
        ).setMethodCallHandler { call, result ->
            when (call.method) {
                "requestTransientRecordingFocus" -> {
                    requestTransientRecordingFocus()
                    result.success(null)
                }
                "releaseRecordingFocus" -> {
                    releaseRecordingFocus()
                    result.success(null)
                }
                "setKeepScreenOn" -> {
                    if (call.arguments == true) {
                        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    } else {
                        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    }
                    result.success(null)
                }
                "bluetoothAudioConnected" -> {
                    result.success(bluetoothAudioConnected())
                }
                "earpieceAvailable" -> result.success(VoiceAudioRoute.earpieceAvailable(this))
                // Equipo (outside the call): Altavoz, Auricular or Bluetooth.
                "setAudioOutput" -> result.success(
                    VoiceAudioRoute.apply(this, call.arguments as? String ?: "speaker"),
                )
                // While a reply plays, it stays on the chosen output.
                "holdAudioOutput" -> VoiceAudioRoute.hold(this) { result.success(null) }
                "unholdAudioOutput" -> {
                    VoiceAudioRoute.unhold()
                    result.success(null)
                }
                "releaseAudioOutput" -> {
                    VoiceAudioRoute.release(this)
                    result.success(null)
                }
                else -> result.notImplemented()
            }
        }
    }

    /** A Bluetooth audio output (car or headset) is connected right now. */
    private fun bluetoothAudioConnected(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return false
        val audioManager = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        return audioManager.getDevices(AudioManager.GET_DEVICES_OUTPUTS).any {
            it.type == android.media.AudioDeviceInfo.TYPE_BLUETOOTH_A2DP ||
                it.type == android.media.AudioDeviceInfo.TYPE_BLUETOOTH_SCO
        }
    }

    override fun onDestroy() {
        VoiceAudioRoute.release(this)
        releaseRecordingFocus()
        super.onDestroy()
    }

    private fun requestTransientRecordingFocus() {
        val audioManager = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        releaseRecordingFocus()

        val focusChangeListener = AudioManager.OnAudioFocusChangeListener {}
        audioFocusChangeListener = focusChangeListener

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val audioAttributes =
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()

            val focusRequest =
                AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                    .setAudioAttributes(audioAttributes)
                    .setWillPauseWhenDucked(true)
                    .setAcceptsDelayedFocusGain(false)
                    .setOnAudioFocusChangeListener(focusChangeListener)
                    .build()

            audioFocusRequest = focusRequest
            audioManager.requestAudioFocus(focusRequest)
            return
        }

        @Suppress("DEPRECATION")
        audioManager.requestAudioFocus(
            focusChangeListener,
            AudioManager.STREAM_MUSIC,
            AudioManager.AUDIOFOCUS_GAIN_TRANSIENT,
        )
    }

    private fun releaseRecordingFocus() {
        val audioManager = getSystemService(Context.AUDIO_SERVICE) as AudioManager

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            audioFocusRequest?.let { audioManager.abandonAudioFocusRequest(it) }
            audioFocusRequest = null
        } else {
            @Suppress("DEPRECATION")
            audioFocusChangeListener?.let { audioManager.abandonAudioFocus(it) }
        }

        audioFocusChangeListener = null
    }
}
