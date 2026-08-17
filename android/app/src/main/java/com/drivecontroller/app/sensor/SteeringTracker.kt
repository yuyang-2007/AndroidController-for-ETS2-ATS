package com.drivecontroller.app.sensor

import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.sqrt

/**
 * 基于重力加速度的方向盘姿态跟踪。
 *
 * 原理：静止时加速度计读数 ≈ -g。设备自然坐标系下，重力矢量在屏幕平面（XY 平面）
 * 内的投影方向随手机绕屏幕法线（Z 轴）旋转而变化，因此 atan2(fy, fx) 即屏幕平面
 * 内的旋转角；校准后与基准角的差值即为方向盘角度，限幅 ±90° 后归一化到 -1..1。
 *
 * 倾斜判定：屏幕平面与水平面的夹角 = Z 轴与竖直方向的夹角 = acos(|fz|/|g|)，
 * 小于 15° 时认为手机接近水平平放，触发「请增加屏幕角度」提示。
 */
class SteeringTracker(
    private val steerSign: Float = 1f,
    private val filterAlpha: Float = 0.22f
) {
    private var fx = 0f
    private var fy = 0f
    private var fz = 0f

    private var baseAngle = 0f
    private var calibrated = false

    /** 方向盘输出，-1（左满）.. 1（右满） */
    var steer = 0f
        private set

    /** 屏幕与水平面的夹角（度），0 = 水平平放 */
    var screenTiltDeg = 90f
        private set

    /** 是否接近水平（夹角 < 15°） */
    val isTooHorizontal: Boolean get() = screenTiltDeg < 15f

    fun update(gx: Float, gy: Float, gz: Float) {
        // 一阶低通滤波，消除抖动
        fx += filterAlpha * (gx - fx)
        fy += filterAlpha * (gy - fy)
        fz += filterAlpha * (gz - fz)

        val g = sqrt(fx * fx + fy * fy + fz * fz)
        if (g < 1e-3f) return

        val cosTilt = (abs(fz) / g).coerceIn(0f, 1f)
        screenTiltDeg = Math.toDegrees(Math.acos(cosTilt.toDouble())).toFloat()

        if (!calibrated) return
        val raw = atan2(fy, fx)
        var d = Math.toDegrees((raw - baseAngle).toDouble()).toFloat()
        d = ((d + 180f) % 360f + 360f) % 360f - 180f
        steer = (steerSign * d / 90f).coerceIn(-1f, 1f)
    }

    /** 将当前旋转角设为基准（0 点） */
    fun calibrate() {
        baseAngle = atan2(fy, fx)
        calibrated = true
        steer = 0f
    }

    fun reset() {
        calibrated = false
        steer = 0f
    }
}
