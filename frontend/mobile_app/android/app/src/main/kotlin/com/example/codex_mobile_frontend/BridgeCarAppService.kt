package com.example.codex_mobile_frontend

import android.content.Intent
import android.content.pm.ApplicationInfo
import androidx.car.app.CarAppService
import androidx.car.app.CarContext
import androidx.car.app.CarToast
import androidx.car.app.Screen
import androidx.car.app.Session
import androidx.car.app.model.Action
import androidx.car.app.model.Header
import androidx.car.app.model.ItemList
import androidx.car.app.model.ListTemplate
import androidx.car.app.model.MessageTemplate
import androidx.car.app.model.Row
import androidx.car.app.model.Template
import androidx.car.app.validation.HostValidator
import androidx.car.app.model.CarColor
import androidx.core.content.ContextCompat
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import java.util.concurrent.Executors

/**
 * Android Auto screen (calling category): the four roles with their pending
 * results. Tapping a role starts the call with it; Android Auto then shows its
 * own in-call screen (its mute also sends what was said). Back on this app's
 * screen during a call: a big «Enviar» and «Colgar». Results arrive as
 * messages (notifications) separately.
 */
class BridgeCarAppService : CarAppService() {
    override fun createHostValidator(): HostValidator {
        val debuggable = applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        return if (debuggable) {
            HostValidator.ALLOW_ALL_HOSTS_VALIDATOR
        } else {
            HostValidator.Builder(applicationContext)
                .addAllowedHosts(androidx.car.app.R.array.hosts_allowlist_sample)
                .build()
        }
    }

    override fun onCreateSession(): Session = object : Session() {
        override fun onCreateScreen(intent: Intent): Screen = RolesScreen(carContext)
    }
}

class RolesScreen(carContext: CarContext) : Screen(carContext) {
    private val io = Executors.newSingleThreadExecutor()
    private var roles: List<CarRole>? = null
    private var problem: String? = null
    private var loading = false

    /** Call in progress (and with whom) the last time the template was built. */
    private var shownCall: String? = null
    private val callListener: () -> Unit = {
        val now = if (CallState.active) CallState.roleId ?: "" else null
        // Only when a call starts, ends or changes role (template refresh quota).
        if (now != shownCall) invalidate()
    }

    init {
        refresh()
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) {
                CallState.addListener(callListener)
                callListener()
            }

            override fun onStop(owner: LifecycleOwner) {
                CallState.removeListener(callListener)
            }
        })
    }

    private fun refresh() {
        if (loading) return
        loading = true
        val bridge = CarBridge.bridgeUrl(carContext)
        if (bridge == null) {
            problem = "Abrí una vez el modo Equipo en el teléfono para elegir el Bridge."
            loading = false
            return
        }
        io.execute {
            val result = try {
                Result.success(CarBridge.fetchRoles(bridge))
            } catch (error: Exception) {
                Result.failure(error)
            }
            ContextCompat.getMainExecutor(carContext).execute {
                loading = false
                result.onSuccess {
                    roles = it
                    problem = null
                }.onFailure {
                    // Offline Bridge: still let Bruno call (the call says what fails).
                    roles = CarBridge.KNOWN_ROLES
                    problem = null
                }
                invalidate()
            }
        }
    }

    override fun onGetTemplate(): Template {
        shownCall = if (CallState.active) CallState.roleId ?: "" else null
        if (CallState.active) return callTemplate()
        val message = problem
        if (message != null) {
            return MessageTemplate.Builder(message)
                .setHeader(Header.Builder().setTitle("Equipo").build())
                .addAction(
                    Action.Builder().setTitle("Reintentar").setOnClickListener {
                        problem = null
                        refresh()
                        invalidate()
                    }.build(),
                )
                .build()
        }
        val list = roles
        val builder = ListTemplate.Builder()
            .setHeader(
                Header.Builder()
                    .setTitle("Equipo")
                    .setStartHeaderAction(Action.APP_ICON)
                    .addEndHeaderAction(
                        Action.Builder().setTitle("Actualizar").setOnClickListener { refresh() }.build(),
                    )
                    .build(),
            )
        if (list == null) {
            builder.setLoading(true)
        } else {
            val items = ItemList.Builder()
            for (role in list) {
                val pending = when (role.pending) {
                    0 -> "Sin pendientes · tocá para hablar"
                    1 -> "1 pendiente · tocá para hablar"
                    else -> "${role.pending} pendientes · tocá para hablar"
                }
                items.addItem(
                    Row.Builder()
                        .setTitle(role.name)
                        .addText(pending)
                        .setOnClickListener { call(role) }
                        .build(),
                )
            }
            builder.setSingleList(items.build())
        }
        return builder.build()
    }

    /** During a call: «Enviar» sends what Bruno said now; «Colgar» ends it. */
    private fun callTemplate(): Template {
        val send = Action.Builder()
            .setTitle("Enviar")
            .setBackgroundColor(CarColor.GREEN)
            .setOnClickListener {
                command(CarCallService.ACTION_SEND)
                CarToast.makeText(carContext, "Enviado", CarToast.LENGTH_SHORT).show()
            }
            .build()
        val hangup = Action.Builder()
            .setTitle("Colgar")
            .setBackgroundColor(CarColor.RED)
            .setOnClickListener { command(CarCallService.ACTION_HANGUP) }
            .build()
        return MessageTemplate.Builder(
            "Hablá normal: cuando te callás se manda solo. «Enviar» lo manda ya.",
        )
            .setHeader(
                Header.Builder()
                    .setTitle("En llamada con ${CallState.roleLabel}")
                    .setStartHeaderAction(Action.APP_ICON)
                    .build(),
            )
            .addAction(send)
            .addAction(hangup)
            .build()
    }

    private fun command(action: String) {
        try {
            carContext.startService(
                Intent(carContext, CarCallService::class.java).setAction(action),
            )
        } catch (error: Exception) {
            CarToast.makeText(carContext, "No pude hablar con la llamada", CarToast.LENGTH_SHORT).show()
        }
    }

    private fun call(role: CarRole) {
        CarBridge.startCall(carContext, role.id, role.name)
        CarToast.makeText(carContext, "Llamando a ${role.name}…", CarToast.LENGTH_SHORT).show()
    }
}
