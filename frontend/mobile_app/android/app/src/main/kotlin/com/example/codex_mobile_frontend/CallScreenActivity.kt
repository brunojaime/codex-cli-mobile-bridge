package com.example.codex_mobile_frontend

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Bundle
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/**
 * The call on the phone: who you are talking to, what is going on, a big
 * «Enviar» (what you said goes now and the role gets to work), «Silenciar»
 * (also sends what you said) and «Colgar». Leaving the screen keeps the call;
 * it closes by itself when the call ends.
 */
class CallScreenActivity : Activity() {
    companion object {
        fun open(context: Context) {
            context.startActivity(
                Intent(context, CallScreenActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
            )
        }

        private const val BG = 0xFF0B0F1A.toInt()
        private const val SEND = 0xFF2FBF71.toInt()
        private const val HANGUP = 0xFFE5484D.toInt()
        private const val NEUTRAL = 0xFF263046.toInt()
    }

    private lateinit var role: TextView
    private lateinit var status: TextView
    private lateinit var heard: TextView
    private lateinit var reply: TextView
    private lateinit var mute: Button
    private val listener: () -> Unit = { render() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED)
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.statusBarColor = BG
        window.navigationBarColor = BG
        setContentView(build())
    }

    override fun onStart() {
        super.onStart()
        CallState.addListener(listener)
        render()
    }

    override fun onStop() {
        CallState.removeListener(listener)
        super.onStop()
    }

    private fun dp(value: Int): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value.toFloat(), resources.displayMetrics).toInt()

    private fun text(size: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
        setTextColor(color)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
        if (bold) typeface = Typeface.DEFAULT_BOLD
        gravity = Gravity.CENTER_HORIZONTAL
    }

    private fun button(label: String, color: Int, height: Int, size: Float, onTap: () -> Unit) =
        Button(this).apply {
            text = label
            isAllCaps = false
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
            typeface = Typeface.DEFAULT_BOLD
            background = GradientDrawable().apply {
                cornerRadius = dp(28).toFloat()
                setColor(color)
            }
            minHeight = dp(height)
            setOnClickListener { onTap() }
        }

    private fun build(): View {
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(BG)
            setPadding(dp(24), dp(48), dp(24), dp(24))
        }
        column.addView(text(14f, 0xFF9AA4B8.toInt()).apply { text = "Llamada con" })
        role = text(34f, Color.WHITE, bold = true)
        column.addView(role)
        status = text(18f, 0xFFB9C3D6.toInt()).apply { setPadding(0, dp(8), 0, dp(16)) }
        column.addView(status)

        val talk = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(4), dp(8), dp(4), dp(8))
        }
        heard = text(17f, Color.WHITE).apply { gravity = Gravity.START }
        reply = text(17f, 0xFF9FD0FF.toInt()).apply {
            gravity = Gravity.START
            setPadding(0, dp(12), 0, 0)
        }
        talk.addView(heard)
        talk.addView(reply)
        column.addView(
            ScrollView(this).apply { addView(talk) },
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f),
        )

        column.addView(
            text(14f, 0xFF9AA4B8.toInt()).apply {
                text = "Hablá normal: cuando te callás se manda solo."
                setPadding(0, dp(8), 0, dp(10))
            },
        )
        val send = button("Enviar", SEND, 96, 28f) { command(CarCallService.ACTION_SEND) }
        send.contentDescription = "Enviar lo que dije"
        column.addView(
            send,
            LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(96)),
        )
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, dp(14), 0, 0)
        }
        mute = button("Silenciar", NEUTRAL, 64, 18f) { command(CarCallService.ACTION_TOGGLE_MUTE) }
        val hangup = button("Colgar", HANGUP, 64, 18f) { command(CarCallService.ACTION_HANGUP) }
        row.addView(mute, LinearLayout.LayoutParams(0, dp(64), 1f).apply { marginEnd = dp(8) })
        row.addView(hangup, LinearLayout.LayoutParams(0, dp(64), 1f).apply { marginStart = dp(8) })
        column.addView(row)
        return column
    }

    private fun command(action: String) {
        startService(Intent(this, CarCallService::class.java).setAction(action))
    }

    private fun render() {
        if (!CallState.active) {
            finish()
            return
        }
        role.text = CallState.roleLabel
        status.text = CallState.status
        val said = CallState.heard
        heard.text = if (said == null) "" else "Vos: $said"
        heard.visibility = if (said == null) View.GONE else View.VISIBLE
        val answer = CallState.reply
        reply.text = if (answer == null) "" else "${CallState.roleLabel}: $answer"
        reply.visibility = if (answer == null) View.GONE else View.VISIBLE
        mute.text = if (CallState.muted) "Activar micrófono" else "Silenciar"
    }
}
