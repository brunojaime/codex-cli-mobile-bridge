package com.example.codex_mobile_frontend

import android.content.Intent
import android.content.pm.ApplicationInfo
import androidx.car.app.CarAppService
import androidx.car.app.CarContext
import androidx.car.app.CarToast
import androidx.car.app.Screen
import androidx.car.app.Session
import androidx.car.app.constraints.ConstraintManager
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
 * screen during a call: a big «Enviar» and «Colgar». When the role proposes
 * quick answers ([[opciones: …]]) they show as rows on a screen pushed over
 * it (tap = say it); it is popped when answered or replaced, so the template
 * step quota never runs out during a long call. Results arrive as messages
 * (notifications) separately.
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

    /** Options shown on the pushed screen (empty: none on top). */
    private var pushedOptions: List<String> = emptyList()
    private val optionsListener: () -> Unit = { followOptions() }

    init {
        refresh()
        CallState.addListener(optionsListener)
        lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onDestroy(owner: LifecycleOwner) {
                CallState.removeListener(optionsListener)
            }
        })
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

    /** The role's quick answers: push them over the call screen, pop when gone. */
    private fun followOptions() {
        val wanted = if (CallState.active) CallState.options else emptyList()
        if (wanted == pushedOptions) return
        val manager = screenManager
        if (manager.top is CallOptionsScreen) manager.pop()
        pushedOptions = wanted
        if (wanted.isNotEmpty()) {
            manager.push(CallOptionsScreen(carContext, CallState.roleLabel, wanted))
        }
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

/**
 * The role's quick answers during the call, as rows (as many as the car
 * allows; the first ones). Tapping one is the same as saying it.
 */
class CallOptionsScreen(
    carContext: CarContext,
    private val roleLabel: String,
    private val options: List<String>,
) : Screen(carContext) {
    override fun onGetTemplate(): Template {
        val limit = try {
            carContext.getCarService(ConstraintManager::class.java)
                .getContentLimit(ConstraintManager.CONTENT_LIMIT_TYPE_LIST)
        } catch (error: Exception) {
            MAX_OPTIONS
        }
        val items = ItemList.Builder()
        for (option in options.take(minOf(limit, MAX_OPTIONS))) {
            items.addItem(
                Row.Builder()
                    .setTitle(option)
                    .setOnClickListener { answer(option) }
                    .build(),
            )
        }
        return ListTemplate.Builder()
            .setHeader(
                Header.Builder()
                    .setTitle("Respondé a ${roleLabel}")
                    .setStartHeaderAction(Action.BACK)
                    .build(),
            )
            .setSingleList(items.build())
            .build()
    }

    private fun answer(option: String) {
        try {
            carContext.startService(
                Intent(carContext, CarCallService::class.java)
                    .setAction(CarCallService.ACTION_OPTION)
                    .putExtra(CarCallService.EXTRA_OPTION, option),
            )
            CarToast.makeText(carContext, option, CarToast.LENGTH_SHORT).show()
        } catch (error: Exception) {
            CarToast.makeText(carContext, "No pude hablar con la llamada", CarToast.LENGTH_SHORT).show()
        }
    }

    companion object {
        /** The Bridge sends at most four. */
        const val MAX_OPTIONS = 4
    }
}
