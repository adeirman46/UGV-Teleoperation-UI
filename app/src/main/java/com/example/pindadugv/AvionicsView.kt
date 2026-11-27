package com.example.pindadugv

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.util.AttributeSet
import android.view.View
import kotlin.math.abs
import kotlin.math.min

class AvionicsView @JvmOverloads constructor(
    context: Context, attrs: AttributeSet? = null, defStyleAttr: Int = 0
) : View(context, attrs, defStyleAttr) {

    private val paintWhite = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        strokeWidth = 2f
        style = Paint.Style.STROKE
    }

    private val paintGreen = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.GREEN
        strokeWidth = 3f
    }

    private val paintRed = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.RED
        style = Paint.Style.FILL
    }

    private val paintBg = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#4D000000") // Gelap Transparan
        style = Paint.Style.FILL
    }

    private val paintText = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textSize = 18f
        textAlign = Paint.Align.CENTER
    }

    private var pitch = 0f
    private var roll = 0f
    private var heading = 0f

    // Method ini akan dipanggil dari MainActivity.kt saat joystick bergerak
    fun setInstrumentData(p: Float, r: Float, h: Float) {
        this.pitch = p
        this.roll = r
        this.heading = h
        invalidate() // Meminta layar menggambar ulang
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width
        val h = height
        val radius = min(w / 2f, h.toFloat()) / 2f - 10f

        val cx1 = w / 4f       // Titik tengah Horizon (Kiri)
        val cy1 = h / 2f
        val cx2 = 3f * w / 4f  // Titik tengah Kompas (Kanan)
        val cy2 = h / 2f

        // ==========================================
        // 1. MENGGAMBAR ARTIFICIAL HORIZON (KIRI)
        // ==========================================
        canvas.drawCircle(cx1, cy1, radius, paintBg)
        canvas.drawCircle(cx1, cy1, radius, paintWhite)

        canvas.save()
        val clipHorizon = Path()
        clipHorizon.addCircle(cx1, cy1, radius, Path.Direction.CW)
        canvas.clipPath(clipHorizon) // Agar garis tidak keluar batas lingkaran

        canvas.translate(cx1, cy1)
        canvas.rotate(roll) // Efek kemiringan (Roll)
        val pitchOffset = pitch * 2f
        canvas.translate(0f, pitchOffset) // Efek menunduk/mendongak (Pitch)

        // Garis ukur kemiringan
        for (i in -4..4) {
            if (i == 0) {
                // Garis tengah asli horizon
                canvas.drawLine(-radius, 0f, radius, 0f, paintWhite)
            } else {
                val y = i * 20f
                val lineW = if (abs(i) % 2 == 0) 20f else 10f
                canvas.drawLine(-lineW, y, lineW, y, paintWhite)
                if (abs(i) % 2 == 0) {
                    canvas.drawText((abs(i) * 10).toString(), -lineW - 15, y + 6, paintText)
                    canvas.drawText((abs(i) * 10).toString(), lineW + 15, y + 6, paintText)
                }
            }
        }
        canvas.restore()

        // Kursor statis pesawat di tengah Horizon
        canvas.drawLine(cx1 - 20, cy1, cx1 - 5, cy1, paintGreen)
        canvas.drawLine(cx1 + 5, cy1, cx1 + 20, cy1, paintGreen)
        canvas.drawLine(cx1, cy1 - 5, cx1, cy1 + 5, paintGreen)

        // ==========================================
        // 2. MENGGAMBAR KOMPAS / HEADING (KANAN)
        // ==========================================
        canvas.drawCircle(cx2, cy2, radius, paintBg)
        canvas.drawCircle(cx2, cy2, radius, paintWhite)

        canvas.save()
        val clipCompass = Path()
        clipCompass.addCircle(cx2, cy2, radius, Path.Direction.CW)
        canvas.clipPath(clipCompass)

        canvas.translate(cx2, cy2)
        canvas.rotate(-heading) // Efek rotasi kompas

        for (i in 0 until 360 step 30) {
            canvas.drawLine(0f, -radius, 0f, -radius + 8, paintWhite)
            when (i) {
                0 -> canvas.drawText("N", 0f, -radius + 28, paintText)
                90 -> canvas.drawText("E", 0f, -radius + 28, paintText)
                180 -> canvas.drawText("S", 0f, -radius + 28, paintText)
                270 -> canvas.drawText("W", 0f, -radius + 28, paintText)
                else -> canvas.drawText((i / 10).toString(), 0f, -radius + 25, paintText)
            }
            canvas.rotate(30f)
        }
        canvas.restore()

        // Jarum Penunjuk Merah Kompas
        val needle = Path()
        needle.moveTo(cx2, cy2 - radius - 2)
        needle.lineTo(cx2 - 8, cy2 - radius + 15)
        needle.lineTo(cx2 + 8, cy2 - radius + 15)
        needle.close()
        canvas.drawPath(needle, paintRed)
    }
}