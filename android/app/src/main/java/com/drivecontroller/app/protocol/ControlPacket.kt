package com.drivecontroller.app.protocol

import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * 13 字节 BLE 数据包协议（little-endian）：
 *   [0]     version = 1
 *   [1..4]  steer    float32, -1..1
 *   [5..8]  throttle float32,  0..1
 *   [9..12] brake    float32,  0..1
 */
object ControlPacket {
    const val VERSION: Byte = 1
    const val SIZE = 13

    fun encode(steer: Float, throttle: Float, brake: Float): ByteArray {
        val buf = ByteBuffer.allocate(SIZE).order(ByteOrder.LITTLE_ENDIAN)
        buf.put(VERSION)
        buf.putFloat(steer.coerceIn(-1f, 1f))
        buf.putFloat(throttle.coerceIn(0f, 1f))
        buf.putFloat(brake.coerceIn(0f, 1f))
        return buf.array()
    }

    fun decode(data: ByteArray): Triple<Float, Float, Float>? {
        if (data.size < SIZE) return null
        val buf = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN)
        if (buf.get().toInt() != VERSION.toInt()) return null
        val steer = buf.float
        val throttle = buf.float
        val brake = buf.float
        return Triple(steer, throttle, brake)
    }
}
