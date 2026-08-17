package com.drivecontroller.app.ui

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.util.AttributeSet
import android.view.MotionEvent
import android.view.View
import com.drivecontroller.app.fx.FxLayer
import com.drivecontroller.app.fx.NoOpFxLayer
import com.drivecontroller.app.input.AxisMapper
import kotlin.math.max
import kotlin.math.min

/**
 * 方向盘控制器主界面（全部自绘）。
 *
 * 布局为意大利国旗式 1:2:1 横条：
 *   左 25% 刹车区 / 中 50% 驾驶区（Drive. 文字）/ 右 25% 油门区。
 * 顶部中央倾斜警告、正中下方校准按钮、左上角连接状态。
 */
class DriveView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null
) : View(context, attrs) {

    companion object {
        private const val LEFT_ZONE = 0.25f
        private const val RIGHT_ZONE = 0.75f
        private const val MAX_STEER_DEG = 90f

        private const val ZONE_BRAKE = 0
        private const val ZONE_THROTTLE = 1
    }

    private class Touch(val zone: Int, var x: Float, var y: Float)

    private val touches = HashMap<Int, Touch>()
    private val active = arrayOfNulls<Touch>(2)

    private var steerValue = 0f
    private var throttleValue = 0f
    private var brakeValue = 0f
    private var tooHorizontal = false
    private var connected: Boolean? = null

    private var warningAlpha = 0f
    private var lastFrameNanos = 0L
    private var fxLayer: FxLayer = NoOpFxLayer()
    private var calibrateListener: (() -> Unit)? = null

    // 预建画笔（onDraw 内不分配对象）
    private val bgColor = Color.rgb(0x80, 0xCC, 0x10)
    private val frostPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = Color.argb(80, 255, 255, 255)
        strokeWidth = 2f
    }
    private val drivePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textAlign = Paint.Align.CENTER
        typeface = Typeface.DEFAULT_BOLD
    }
    private val calibratePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textAlign = Paint.Align.CENTER
        typeface = Typeface.DEFAULT_BOLD
        flags = flags or Paint.UNDERLINE_TEXT_FLAG
    }
    private val warnPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textAlign = Paint.Align.CENTER
        typeface = Typeface.DEFAULT_BOLD
    }
    private val statusPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE
        textAlign = Paint.Align.LEFT
    }
    private val radialPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }

    private val leftZone = RectF()
    private val rightZone = RectF()

    init {
        lastFrameNanos = System.nanoTime()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        leftZone.set(0f, 0f, w * LEFT_ZONE, h.toFloat())
        rightZone.set(w * RIGHT_ZONE, 0f, w.toFloat(), h.toFloat())
        fxLayer.onLayout(w, h)
    }

    override fun onDraw(canvas: Canvas) {
        val now = System.nanoTime()
        val dtMs = max((now - lastFrameNanos) / 1_000_000L, 1L)
        lastFrameNanos = now

        // 纯色背景
        canvas.drawColor(bgColor)

        // 左右操作区
        drawZone(canvas, leftZone, brakeValue, active[ZONE_BRAKE])
        drawZone(canvas, rightZone, throttleValue, active[ZONE_THROTTLE])

        // 中央 Drive. 文字：随手机转动反向旋转，保持人眼正立
        val driveDeg = -steerValue * MAX_STEER_DEG
        val cx = width / 2f
        val cy = height / 2f
        drivePaint.textSize = min(width, height) * 0.14f
        val baseline = cy - (drivePaint.ascent() + drivePaint.descent()) / 2f
        canvas.save()
        canvas.rotate(driveDeg, cx, cy)
        canvas.drawText("Drive.", cx, baseline, drivePaint)
        canvas.restore()

        // 校准按钮（正中下方，白色黑体带下划线）
        drawCalibrate(canvas)

        // 顶部警告文字（淡入淡出）
        updateWarningAlpha(dtMs)
        if (warningAlpha > 0.01f) {
            warnPaint.alpha = (warningAlpha * 255).toInt()
            warnPaint.textSize = min(width, height) * 0.05f
            canvas.drawText("请增加屏幕角度", width / 2f, height * 0.07f, warnPaint)
        }

        // 左上角连接状态小字
        connected?.let { c ->
            statusPaint.textSize = min(width, height) * 0.032f
            statusPaint.alpha = 200
            canvas.drawText(
                if (c) "BLE 已连接" else "BLE 未连接",
                width * 0.02f,
                height * 0.055f,
                statusPaint
            )
        }

        // 预留特效层
        if (fxLayer.enabled) {
            fxLayer.draw(canvas, dtMs)
        }
    }

    private fun drawZone(canvas: Canvas, zone: RectF, value: Float, touch: Touch?) {
        canvas.save()
        canvas.clipRect(zone)

        // 半透明磨砂基色
        frostPaint.color = Color.argb(38, 255, 255, 255)
        canvas.drawRect(zone, frostPaint)

        // 开度决定基准颜色深度：0 最浅，1 最深
        if (value > 0.001f) {
            val a = (30 + value * 130).toInt().coerceAtMost(160)
            frostPaint.color = Color.argb(a, 0, 30, 0)
            canvas.drawRect(zone, frostPaint)
        }

        // 按压径向渐变：以触点为圆心，越近越深
        if (touch != null) {
            val radius = max(zone.width(), zone.height()) * 1.2f
            val pa = (60 + value * 160).toInt().coerceAtMost(220)
            radialPaint.shader = RadialGradient(
                touch.x,
                touch.y,
                radius,
                intArrayOf(Color.argb(pa, 0, 0, 0), Color.argb(0, 0, 0, 0)),
                floatArrayOf(0f, 1f),
                Shader.TileMode.CLAMP
            )
            canvas.drawRect(zone, radialPaint)
            radialPaint.shader = null
        }

        // 磨砂玻璃边缘高光
        canvas.drawRect(zone, strokePaint)
        canvas.restore()
    }

    private fun drawCalibrate(canvas: Canvas) {
        calibratePaint.textSize = min(width, height) * 0.055f
        val baseline = height - height * 0.06f
        canvas.drawText("校准", width / 2f, baseline, calibratePaint)
    }

    private fun inCalibrateRegion(x: Float, y: Float): Boolean {
        val top = height - height * 0.16f
        return y >= top && x >= width * 0.30f && x <= width * 0.70f
    }

    private fun updateWarningAlpha(dtMs: Long) {
        val target = if (tooHorizontal) 1f else 0f
        val speed = dtMs / 600f
        warningAlpha = if (target > warningAlpha) {
            min(warningAlpha + speed, 1f)
        } else {
            max(warningAlpha - speed, 0f)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                val x = event.x
                val y = event.y
                if (inCalibrateRegion(x, y)) {
                    calibrateListener?.invoke()
                    return true
                }
                val pid = event.getPointerId(0)
                zoneForX(x)?.let { touches[pid] = Touch(it, x, y) }
            }

            MotionEvent.ACTION_POINTER_DOWN -> {
                val idx = event.actionIndex
                val pid = event.getPointerId(idx)
                val x = event.getX(idx)
                val y = event.getY(idx)
                zoneForX(x)?.let { touches[pid] = Touch(it, x, y) }
            }

            MotionEvent.ACTION_MOVE -> {
                for (i in 0 until event.pointerCount) {
                    val pid = event.getPointerId(i)
                    touches[pid]?.let {
                        it.x = event.getX(i)
                        it.y = event.getY(i)
                    }
                }
            }

            MotionEvent.ACTION_POINTER_UP -> {
                val pid = event.getPointerId(event.actionIndex)
                touches.remove(pid)
            }

            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                touches.clear()
            }
        }
        updateActive()
        recompute()
        invalidate()
        return true
    }

    private fun zoneForX(x: Float): Int? {
        return when {
            x < width * LEFT_ZONE -> ZONE_BRAKE
            x >= width * RIGHT_ZONE -> ZONE_THROTTLE
            else -> null
        }
    }

    private fun updateActive() {
        active[ZONE_BRAKE] = touches.values.firstOrNull { it.zone == ZONE_BRAKE }
        active[ZONE_THROTTLE] = touches.values.firstOrNull { it.zone == ZONE_THROTTLE }
    }

    private fun recompute() {
        brakeValue = active[ZONE_BRAKE]
            ?.let { AxisMapper.fromTouchY(it.y, height.toFloat()) } ?: 0f
        throttleValue = active[ZONE_THROTTLE]
            ?.let { AxisMapper.fromTouchY(it.y, height.toFloat()) } ?: 0f
    }

    // ---- 对外接口 ----

    val steer: Float get() = steerValue
    val throttle: Float get() = throttleValue
    val brake: Float get() = brakeValue

    fun setSteer(v: Float) {
        steerValue = v
        fxLayer.onSteerChanged(v)
        invalidate()
    }

    fun setTooHorizontal(v: Boolean) {
        if (tooHorizontal != v) {
            tooHorizontal = v
            invalidate()
        }
    }

    fun setConnected(v: Boolean?) {
        connected = v
        invalidate()
    }

    fun setCalibrationListener(l: () -> Unit) {
        calibrateListener = l
    }

    fun setFxLayer(layer: FxLayer) {
        fxLayer = layer
        invalidate()
    }
}
