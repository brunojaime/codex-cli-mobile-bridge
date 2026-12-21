package com.example.codex_mobile_frontend

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.telecom.DisconnectCause
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.Person
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.core.telecom.CallAttributesCompat
import androidx.core.telecom.CallControlScope
import androidx.core.telecom.CallEndpointCompat
import androidx.core.telecom.CallsManager
import io.flutter.FlutterInjector
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.embedding.engine.dart.DartExecutor
import io.flutter.plugin.common.MethodChannel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch

/**
 * The voice conversation with a role as a phone call (Core-Telecom): Android
 * Auto shows it as an ongoing call and routes the microphone and speakers to
 * the car. The conversation itself runs in a headless Flutter engine
 * (Dart entrypoint `carCallMain`), the same voice mode as on the phone.
 */
class CarCallService : Service() {
    companion object {
        const val ACTION_START = "com.nienfos.bridge.car.START_CALL"
        const val ACTION_HANGUP = "com.nienfos.bridge.car.HANGUP"
        /** «Enviar»: what Bruno said goes now (phone screen, notification, car). */
        const val ACTION_SEND = "com.nienfos.bridge.car.SEND"
        const val ACTION_TOGGLE_MUTE = "com.nienfos.bridge.car.TOGGLE_MUTE"
        /** A quick answer (the role's [[opciones]]) tapped on the phone or in the car. */
        const val ACTION_OPTION = "com.nienfos.bridge.car.OPTION"
        const val EXTRA_OPTION = "option"
        const val EXTRA_ROLE_ID = "role_id"
        const val EXTRA_ROLE_LABEL = "role_label"
        /** Started from the phone: show the call screen. */
        const val EXTRA_SHOW_SCREEN = "show_screen"
        private const val CHANNEL_ID = "car_call"
        private const val NOTIFICATION_ID = 4711
        private const val TAG = "CarCallService"

        /** Role of the call in progress (null when there is none). */
        @Volatile
        var activeRoleId: String? = null
            private set
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val main = Handler(Looper.getMainLooper())
    private var callJob: Job? = null
    private var control: CallControlScope? = null
    private var engine: FlutterEngine? = null
    private var dartChannel: MethodChannel? = null
    private var roleId: String = CarBridge.DEFAULT_ROLE
    private var roleLabel: String = "Encargado"
    private var ending = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_HANGUP -> {
                hangUp()
                return START_NOT_STICKY
            }
            ACTION_OPTION -> {
                val option = intent.getStringExtra(EXTRA_OPTION)
                if (callJob == null || option.isNullOrBlank()) {
                    if (callJob == null) stopSelf()
                } else {
                    dartChannel?.invokeMethod("option", option)
                }
                return START_NOT_STICKY
            }
            ACTION_SEND, ACTION_TOGGLE_MUTE -> {
                if (callJob == null) {
                    stopSelf() // No call: nothing to send.
                } else {
                    val method = if (intent.action == ACTION_SEND) "send" else "toggleMute"
                    dartChannel?.invokeMethod(method, null)
                }
                return START_NOT_STICKY
            }
            ACTION_START -> {
                val requested = intent.getStringExtra(EXTRA_ROLE_ID) ?: CarBridge.DEFAULT_ROLE
                val label = intent.getStringExtra(EXTRA_ROLE_LABEL) ?: CarBridge.roleLabel(requested)
                if (callJob != null) {
                    // Already talking: the new role takes over the same call.
                    if (requested != roleId) {
                        roleId = requested
                        roleLabel = label
                        activeRoleId = requested
                        CallState.role(requested, label)
                        dartChannel?.invokeMethod("switchRole", mapOf("role_id" to requested))
                        postCallNotification()
                    }
                    if (intent.getBooleanExtra(EXTRA_SHOW_SCREEN, false)) CallScreenActivity.open(this)
                    return START_NOT_STICKY
                }
                roleId = requested
                roleLabel = label
                startCall()
                if (callJob != null && intent.getBooleanExtra(EXTRA_SHOW_SCREEN, false)) {
                    CallScreenActivity.open(this)
                }
            }
            else -> stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun startCall() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO)
            != PackageManager.PERMISSION_GRANTED
        ) {
            failBeforeCall("Abrí la app en el teléfono y dale permiso de micrófono.")
            return
        }
        val bridge = CarBridge.bridgeUrl(this)
        if (bridge == null) {
            failBeforeCall("Abrí una vez el modo Equipo en el teléfono para elegir el Bridge.")
            return
        }
        createChannel()
        val notification = callNotification()
        try {
            val types = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                ServiceInfo.FOREGROUND_SERVICE_TYPE_PHONE_CALL or
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            } else {
                0
            }
            ServiceCompat.startForeground(this, NOTIFICATION_ID, notification, types)
        } catch (error: Exception) {
            // Microphone type refused (background start): the call type alone
            // still lets an ongoing Telecom call record.
            Log.w(TAG, "Foreground with microphone refused, retrying as phone call", error)
            try {
                val types = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_PHONE_CALL
                } else {
                    0
                }
                ServiceCompat.startForeground(this, NOTIFICATION_ID, notification, types)
            } catch (again: Exception) {
                Log.e(TAG, "Cannot start the call service", again)
                failBeforeCall("Android no dejó iniciar la llamada. Abrí la app y probá de nuevo.")
                return
            }
        }
        activeRoleId = roleId
        CallState.started(roleId, roleLabel)
        val callsManager = CallsManager(this)
        callJob = scope.launch {
            try {
                callsManager.registerAppWithTelecom(CallsManager.CAPABILITY_BASELINE)
                val attributes = CallAttributesCompat(
                    roleLabel,
                    Uri.parse("bridge:$roleId"),
                    CallAttributesCompat.DIRECTION_OUTGOING,
                    CallAttributesCompat.CALL_TYPE_AUDIO_CALL,
                    CallAttributesCompat.SUPPORTS_SET_INACTIVE,
                )
                callsManager.addCall(
                    attributes,
                    { _ -> }, // onAnswer: outgoing calls are never answered here.
                    { _ -> main.post { finish() } }, // onDisconnect (car, Bluetooth, system).
                    { }, // onSetActive
                    { }, // onSetInactive
                ) {
                    control = this
                    launch {
                        setActive()
                        startConversation(bridge)
                    }
                    launch { preferCarAudio(this@addCall) }
                    launch {
                        isMuted.distinctUntilChanged().collect { muted ->
                            dartChannel?.invokeMethod("mute", muted)
                        }
                    }
                }
            } catch (cancelled: CancellationException) {
                throw cancelled // Hung up: not a failure.
            } catch (error: Exception) {
                if (ending) return@launch
                Log.e(TAG, "Telecom refused the call", error)
                main.post {
                    notifyProblem("No pude iniciar la llamada con ${roleLabel}.")
                    finish()
                }
            }
        }
    }

    /**
     * The car (projection or Bluetooth) first, then a headset, else speaker.
     * Also when the car connects in the middle of the call: Bruno never has
     * to pick the output (Telecom then takes the car's microphone too).
     */
    private suspend fun preferCarAudio(scope: CallControlScope) {
        var known = emptySet<String>()
        combine(scope.availableEndpoints, scope.currentCallEndpoint) { available, current ->
            available to current
        }.collect { (available, current) ->
            val preferred = preferredEndpoint(available)
            val fresh = available.filter { it.identifier.toString() !in known }
            known = available.map { it.identifier.toString() }.toSet()
            val carJustArrived = fresh.any { isCar(it) }
            val switch = preferred != null && preferred.identifier != current.identifier && (
                current.type == CallEndpointCompat.TYPE_EARPIECE || (carJustArrived && isCar(preferred))
            )
            if (switch && preferred != null) {
                Log.i(TAG, "Call audio to ${preferred.name} (type ${preferred.type})")
                scope.requestEndpointChange(preferred)
            }
        }
    }

    private fun isCar(endpoint: CallEndpointCompat) =
        endpoint.type == CallEndpointCompat.TYPE_STREAMING ||
            endpoint.type == CallEndpointCompat.TYPE_BLUETOOTH

    private fun preferredEndpoint(available: List<CallEndpointCompat>): CallEndpointCompat? =
        available.firstOrNull { it.type == CallEndpointCompat.TYPE_STREAMING }
            ?: available.firstOrNull { it.type == CallEndpointCompat.TYPE_BLUETOOTH }
            ?: available.firstOrNull { it.type == CallEndpointCompat.TYPE_WIRED_HEADSET }
            ?: available.firstOrNull { it.type == CallEndpointCompat.TYPE_SPEAKER }

    private fun startConversation(bridge: String) {
        val loader = FlutterInjector.instance().flutterLoader()
        loader.startInitialization(applicationContext)
        loader.ensureInitializationComplete(applicationContext, null)
        val flutter = FlutterEngine(applicationContext)
        engine = flutter
        val messenger = flutter.dartExecutor.binaryMessenger
        // The voice mode asks for audio focus on the phone; Telecom owns it now.
        MethodChannel(messenger, "codex_mobile_frontend/audio_focus").setMethodCallHandler { call, result ->
            when (call.method) {
                "bluetoothAudioConnected" -> result.success(true)
                else -> result.success(null)
            }
        }
        val channel = MethodChannel(messenger, "codex_mobile_frontend/car_call")
        channel.setMethodCallHandler { call, result ->
            when (call.method) {
                "callArgs" -> result.success(
                    mapOf("bridge" to bridge, "role_id" to roleId, "role_label" to roleLabel),
                )
                "ended" -> {
                    result.success(null)
                    hangUp()
                }
                "failed" -> {
                    result.success(null)
                    notifyProblem(call.arguments as? String ?: "Se cortó la charla con el Bridge.")
                    hangUp()
                }
                "status" -> {
                    result.success(null)
                    postCallNotification(call.arguments as? String)
                }
                "state" -> {
                    result.success(null)
                    (call.arguments as? Map<*, *>)?.let { CallState.update(it) }
                }
                else -> result.notImplemented()
            }
        }
        dartChannel = channel
        flutter.dartExecutor.executeDartEntrypoint(
            DartExecutor.DartEntrypoint(loader.findAppBundlePath(), "carCallMain"),
        )
    }

    private fun hangUp() {
        val scopeOfCall = control
        if (scopeOfCall == null) {
            finish()
            return
        }
        scope.launch {
            try {
                scopeOfCall.disconnect(DisconnectCause(DisconnectCause.LOCAL))
            } catch (error: Exception) {
                Log.w(TAG, "Disconnect failed", error)
            }
            finish()
        }
    }

    private fun finish() {
        if (ending) return
        ending = true
        activeRoleId = null
        CallState.ended()
        val channel = dartChannel
        dartChannel = null
        if (channel != null) {
            channel.invokeMethod("hangup", null)
            // Let Dart stop the microphone and the player before the engine goes.
            main.postDelayed({ destroyEngine() }, 600)
        } else {
            destroyEngine()
        }
        control = null
        callJob?.cancel()
        callJob = null
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun destroyEngine() {
        engine?.destroy()
        engine = null
    }

    override fun onDestroy() {
        if (!ending) finish()
        destroyEngine()
        scope.cancel()
        super.onDestroy()
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java)
        if (manager.getNotificationChannel(CHANNEL_ID) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Llamada con el equipo", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Charla de voz con un rol en curso (también en Android Auto)."
                    setSound(null, null)
                },
            )
        }
    }

    private fun callNotification(status: String? = null): Notification {
        val hangup = PendingIntent.getService(
            this,
            1,
            Intent(this, CarCallService::class.java).setAction(ACTION_HANGUP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        // Tapping the call opens its screen on the phone (Enviar, Silenciar, Colgar).
        val open = PendingIntent.getActivity(
            this,
            2,
            Intent(this, CallScreenActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val send = PendingIntent.getService(
            this,
            3,
            Intent(this, CarCallService::class.java).setAction(ACTION_SEND),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val caller = Person.Builder().setName(roleLabel).setImportant(true).build()
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle(roleLabel)
            .setContentText(status ?: "Charla en curso")
            .setOngoing(true)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setContentIntent(open)
            .setStyle(NotificationCompat.CallStyle.forOngoingCall(caller, hangup))
            .addAction(NotificationCompat.Action.Builder(null, "Enviar", send).build())
            .build()
    }

    private fun postCallNotification(status: String? = null) {
        if (ending) return
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        NotificationManagerCompat.from(this).notify(NOTIFICATION_ID, callNotification(status))
    }

    private fun failBeforeCall(message: String) {
        notifyProblem(message)
        ending = true
        stopSelf()
    }

    private fun notifyProblem(message: String) {
        createChannel()
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("Llamada con el equipo")
            .setContentText(message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message))
            .setAutoCancel(true)
            .build()
        NotificationManagerCompat.from(this).notify(NOTIFICATION_ID + 1, notification)
    }
}
