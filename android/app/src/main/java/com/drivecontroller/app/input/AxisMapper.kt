package com.drivecontroller.app.input

/**
 * 触摸高度 → 油门/刹车开度（0..1）的线性映射。
 *
 * 规则：屏幕最下边为 0，向上线性增加，距顶部 1/3 处达到 1，
 * 再向上保持 1。即 value = clamp((H - y) / (2H/3), 0, 1)。
 */
object AxisMapper {
    fun fromTouchY(y: Float, height: Float): Float {
        if (height <= 0f) return 0f
        val v = (height - y) / (height * 2f / 3f)
        return v.coerceIn(0f, 1f)
    }
}
