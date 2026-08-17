package com.drivecontroller.app.net

import android.util.Log
import com.drivecontroller.app.protocol.ControlPacket
import java.io.OutputStream
import java.net.ServerSocket
import java.net.Socket
import java.util.Timer
import java.util.TimerTask
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread

/**
 * 有线传输（USB-ADB）：在手机上监听 TCP 端口，电脑端执行
 * `adb forward tcp:45450 tcp:45450` 后即可通过 127.0.0.1:45450 读取数据，
 * 走 USB 物理链路，比 BLE 更稳定。
 *
 * 帧协议：[magic 0xDC][len u16 little-endian][payload 13 字节 ControlPacket]，
 * 负载内容与 BLE notify 完全一致。
 */
class TcpServer(
    private val onConnectionChanged: (Boolean) -> Unit
) {
    companion object {
        private const val TAG = "DriveController"
        const val PORT = 45450
        private const val MAGIC: Byte = 0xDC.toByte()
        private const val SEND_INTERVAL_MS = 20L
    }

    private val packet = AtomicReference(ControlPacket.encode(0f, 0f, 0f))
    @Volatile private var serverSocket: ServerSocket? = null
    @Volatile private var client: Socket? = null
    @Volatile private var running = false
    private var timer: Timer? = null

    fun start() {
        if (running) return
        running = true
        thread(name = "DriveController-Tcp", isDaemon = true) {
            try {
                val ss = ServerSocket(PORT, 2)
                serverSocket = ss
                Log.i(TAG, "TCP server listening on 0.0.0.0:$PORT")
                while (running) {
                    try {
                        val sock = ss.accept()
                        Log.i(TAG, "TCP client connected: ${sock.inetAddress?.hostAddress}")
                        client?.close() // 只保留最新一个客户端
                        client = sock
                        startSender(sock)
                        onConnectionChanged(true)
                    } catch (e: Exception) {
                        if (running) Log.w(TAG, "TCP accept failed", e)
                    }
                }
            } catch (e: Exception) {
                if (running) Log.w(TAG, "TCP server failed", e)
            }
        }
    }

    private fun startSender(sock: Socket) {
        timer?.cancel()
        timer = Timer("DriveController-Tcp", false).apply {
            scheduleAtFixedRate(object : TimerTask() {
                override fun run() {
                    if (sock.isClosed) {
                        cancel()
                        return
                    }
                    try {
                        writeFrame(sock, packet.get())
                    } catch (e: Exception) {
                        Log.w(TAG, "TCP send failed", e)
                        cancel()
                        try { sock.close() } catch (_: Exception) {}
                    }
                }
            }, 0L, SEND_INTERVAL_MS)
        }
    }

    private fun writeFrame(sock: Socket, payload: ByteArray) {
        val out: OutputStream = sock.getOutputStream()
        out.write(MAGIC.toInt())
        out.write(payload.size and 0xFF)
        out.write((payload.size shr 8) and 0xFF)
        out.write(payload)
        out.flush()
    }

    fun send(steer: Float, throttle: Float, brake: Float) {
        packet.set(ControlPacket.encode(steer, throttle, brake))
    }

    fun stop() {
        running = false
        timer?.cancel()
        timer = null
        try { client?.close() } catch (_: Exception) {}
        client = null
        try { serverSocket?.close() } catch (_: Exception) {}
        serverSocket = null
        Log.i(TAG, "TCP server stopped")
    }
}
