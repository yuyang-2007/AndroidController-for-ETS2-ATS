package com.drivecontroller.app.fx

import android.graphics.Canvas

/**
 * 未来炫酷特效预留接口。
 *
 * 当前提供空实现 [NoOpFxLayer] 且默认关闭，不产生任何绘制开销。
 * 未来可实现粒子、光晕、速度线等特效并注入 [com.drivecontroller.app.ui.DriveView]。
 */
interface FxLayer {
    val enabled: Boolean

    fun onLayout(width: Int, height: Int) {}
    fun onSteerChanged(steer: Float) {}
    fun draw(canvas: Canvas, dtMs: Long) {}
}

class NoOpFxLayer : FxLayer {
    override val enabled: Boolean = false
}
