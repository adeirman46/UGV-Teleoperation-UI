package com.example.pindadugv

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import androidx.core.graphics.toColorInt
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

class JoystickView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
    defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    var onJoystickMoved: ((throttle: Int, steering: Int) -> Unit)? = null

    fun setOnMoveListener(listener: (Int, Int) -> Unit) {
        this.onJoystickMoved = listener
    }

    private var centerX = 0f
    private var centerY = 0f
    private var baseRadius = 0f
    private var hatRadius = 0f
    private var hatX = 0f
    private var hatY = 0f

    // Kunci pointer ID khusus jari yang memegang joystick
    private var activePointerId = MotionEvent.INVALID_POINTER_ID

    private val basePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = "#55222222".toColorInt()
        style = Paint.Style.FILL
    }
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = "#8800E5FF".toColorInt()
        style = Paint.Style.STROKE
        strokeWidth = 4f
    }
    private val hatPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = "#CC00B0FF".toColorInt()
        style = Paint.Style.FILL
    }
    private val hatStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        style = Paint.Style.STROKE
        strokeWidth = 3f
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        centerX = w / 2f
        centerY = h / 2f
        baseRadius = min(w, h) / 2f * 0.85f
        hatRadius = baseRadius * 0.38f
        hatX = centerX
        hatY = centerY
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        canvas.drawCircle(centerX, centerY, baseRadius, basePaint)
        canvas.drawCircle(centerX, centerY, baseRadius, ringPaint)
        canvas.drawCircle(centerX, centerY, baseRadius * 0.5f, ringPaint)

        canvas.drawCircle(hatX, hatY, hatRadius, hatPaint)
        canvas.drawCircle(hatX, hatY, hatRadius, hatStrokePaint)
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                performClick()
                parent?.requestDisallowInterceptTouchEvent(true)
                activePointerId = event.getPointerId(0)
                updateJoystickPosition(event.getX(0), event.getY(0))
                return true
            }

            MotionEvent.ACTION_POINTER_DOWN -> {
                // Jika joystick belum punya active pointer, ambil pointer baru ini
                if (activePointerId == MotionEvent.INVALID_POINTER_ID) {
                    val index = event.actionIndex
                    activePointerId = event.getPointerId(index)
                    updateJoystickPosition(event.getX(index), event.getY(index))
                }
                return true
            }

            MotionEvent.ACTION_MOVE -> {
                val pointerIndex = event.findPointerIndex(activePointerId)
                if (pointerIndex != -1) {
                    updateJoystickPosition(event.getX(pointerIndex), event.getY(pointerIndex))
                }
                return true
            }

            MotionEvent.ACTION_POINTER_UP -> {
                val pointerIndex = event.actionIndex
                val pointerId = event.getPointerId(pointerIndex)
                // Hanya reset jika yang diangkat adalah jari yang memegang joystick
                if (pointerId == activePointerId) {
                    resetJoystick()
                }
                return true
            }

            MotionEvent.ACTION_UP -> {
                resetJoystick()
                parent?.requestDisallowInterceptTouchEvent(false)
                return true
            }

            MotionEvent.ACTION_CANCEL -> {
                // Abaikan jika pointer masih valid dan masih ditahan
                resetJoystick()
                parent?.requestDisallowInterceptTouchEvent(false)
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    private fun updateJoystickPosition(touchX: Float, touchY: Float) {
        val dx = touchX - centerX
        val dy = touchY - centerY
        val distance = sqrt((dx * dx + dy * dy).toDouble()).toFloat()

        if (distance < baseRadius) {
            hatX = touchX
            hatY = touchY
        } else {
            val angle = atan2(dy.toDouble(), dx.toDouble())
            hatX = (centerX + cos(angle) * baseRadius).toFloat()
            hatY = (centerY + sin(angle) * baseRadius).toFloat()
        }

        val steering = (((hatX - centerX) / baseRadius) * 100).toInt().coerceIn(-100, 100)
        val throttle = (-((hatY - centerY) / baseRadius) * 100).toInt().coerceIn(-100, 100)

        onJoystickMoved?.invoke(throttle, steering)
        invalidate()
    }

    private fun resetJoystick() {
        activePointerId = MotionEvent.INVALID_POINTER_ID
        hatX = centerX
        hatY = centerY
        onJoystickMoved?.invoke(0, 0)
        invalidate()
    }
}