package com.drivecontroller.app.ble

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothGattServer
import android.bluetooth.BluetoothGattServerCallback
import android.bluetooth.BluetoothGattService
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothManager
import android.bluetooth.le.AdvertiseCallback
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertiseSettings
import android.bluetooth.le.BluetoothLeAdvertiser
import android.content.Context
import android.os.Build
import android.os.ParcelUuid
import android.util.Log
import com.drivecontroller.app.protocol.ControlPacket
import java.util.Timer
import java.util.TimerTask
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference

/**
 * BLE 外设：启动 GATT Server + 广播（免配对），
 * 当电脑端客户端订阅 notify 后，以 50Hz 推送最新控制数据包。
 */
class BlePeripheral(
    private val context: Context,
    private val onConnectionChanged: (Boolean) -> Unit
) {
    companion object {
        private const val TAG = "DriveController"

        const val SERVICE_UUID = "0000ffd0-0000-1000-8000-00805f9b34fb"
        const val CHAR_UUID = "0000ffd1-0000-1000-8000-00805f9b34fb"
        private const val CCCD_UUID = "00002902-0000-1000-8000-00805f9b34fb"
        private const val SEND_INTERVAL_MS = 20L
    }

    private val bluetoothManager =
        context.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
    private val adapter: BluetoothAdapter? = bluetoothManager.adapter

    private var gattServer: BluetoothGattServer? = null
    private var advertiser: BluetoothLeAdvertiser? = null
    @Volatile private var client: BluetoothDevice? = null
    private val packet = AtomicReference(ControlPacket.encode(0f, 0f, 0f))
    private var timer: Timer? = null
    @Volatile private var running = false

    private val gattCallback = object : BluetoothGattServerCallback() {
        override fun onConnectionStateChange(device: BluetoothDevice?, status: Int, newState: Int) {
            if (newState == BluetoothProfile.STATE_CONNECTED) {
                client = device
                Log.i(TAG, "BLE client connected: ${device?.address}")
                onConnectionChanged(true)
            } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                client = null
                Log.i(TAG, "BLE client disconnected")
                onConnectionChanged(false)
            }
        }

        override fun onCharacteristicReadRequest(
            device: BluetoothDevice?,
            requestId: Int,
            offset: Int,
            characteristic: BluetoothGattCharacteristic?
        ) {
            val value = characteristic?.value ?: ByteArray(0)
            gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, offset, value)
        }

        override fun onDescriptorReadRequest(
            device: BluetoothDevice?,
            requestId: Int,
            offset: Int,
            descriptor: BluetoothGattDescriptor?
        ) {
            val value = descriptor?.value ?: ByteArray(0)
            gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, offset, value)
        }

        override fun onDescriptorWriteRequest(
            device: BluetoothDevice?,
            requestId: Int,
            descriptor: BluetoothGattDescriptor?,
            preparedWrite: Boolean,
            responseNeeded: Boolean,
            offset: Int,
            value: ByteArray?
        ) {
            // 记录客户端对特征（CCCD）的订阅写入，用于排查 notification 收不到的问题
            try {
                val descUuid = descriptor?.uuid?.toString()
                val valHex = value?.joinToString("") { "%02X".format(it) } ?: "null"
                Log.i(TAG, "descriptor write: uuid=$descUuid value=$valHex device=${device?.address}")
            } catch (_: Exception) {
            }
            if (responseNeeded) {
                gattServer?.sendResponse(device, requestId, BluetoothGatt.GATT_SUCCESS, offset, null)
            }
        }
    }

    private val advertiseCallback = object : AdvertiseCallback() {
        override fun onStartSuccess(settingsInEffect: AdvertiseSettings?) {
            Log.i(TAG, "BLE advertising started")
        }

        override fun onStartFailure(errorCode: Int) {
            Log.e(TAG, "BLE advertising failed, code=$errorCode")
        }
    }

    @SuppressLint("MissingPermission")
    fun start() {
        if (running) return
        val a = adapter
        if (a == null || !a.isEnabled) {
            Log.w(TAG, "Bluetooth not available or disabled")
            onConnectionChanged(false)
            return
        }
        startServer()
        startAdvertising()
        running = true
        timer = Timer("DriveController-BLE", false).apply {
            scheduleAtFixedRate(object : TimerTask() {
                override fun run() {
                    val server = gattServer ?: return
                    val device = client ?: return
                    try {
                        val ch = server.getService(UUID.fromString(SERVICE_UUID))
                            ?.getCharacteristic(UUID.fromString(CHAR_UUID))
                            ?: return
                        notifyPacket(server, device, ch, packet.get())
                    } catch (e: Exception) {
                        Log.w(TAG, "notify failed", e)
                    }
                }
            }, 0L, SEND_INTERVAL_MS)
        }
    }

    fun send(steer: Float, throttle: Float, brake: Float) {
        packet.set(ControlPacket.encode(steer, throttle, brake))
    }

    /**
     * 向已订阅客户端推送数据包（notification 模式，与特征声明的 PROPERTY_NOTIFY 匹配）。
     * API 33+ 使用 4 参数 notifyCharacteristicChanged（直接带 value）；
     * 低版本需先 ch.value = value，再调用 3 参数方法：
     *   API 26-32 -> notifyCharacteristicChanged(device, ch, confirm)
     *   API < 26  -> notifyCharacteristic(device, ch, confirm)
     * （华为鸿蒙的 SDK_INT 通常 < 33，因此会走反射分支，此处必须用 3 参数签名）
     */
    private val notifyLogCount = java.util.concurrent.atomic.AtomicInteger(0)

    @SuppressLint("MissingPermission")
    private fun notifyPacket(
        server: BluetoothGattServer,
        device: BluetoothDevice,
        ch: BluetoothGattCharacteristic,
        value: ByteArray
    ) {
        var ok = false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            // 某些厂商（鸿蒙）SDK 中该方法签名有差异，忽略返回值避免类型推断问题
            server.notifyCharacteristicChanged(device, ch, false, value)
            ok = true
        } else {
            ch.value = value
            // 优先 API 26+ 的 3 参数 notifyCharacteristicChanged
            try {
                val m1 = BluetoothGattServer::class.java.getMethod(
                    "notifyCharacteristicChanged",
                    BluetoothDevice::class.java,
                    BluetoothGattCharacteristic::class.java,
                    Boolean::class.javaPrimitiveType
                )
                ok = m1.invoke(server, device, ch, false) as Boolean
            } catch (e: Exception) {
                Log.w(TAG, "notifyCharacteristicChanged(3-arg) unavailable", e)
            }
            if (!ok) {
                // 退回 API < 26 的 notifyCharacteristic
                try {
                    val m2 = BluetoothGattServer::class.java.getMethod(
                        "notifyCharacteristic",
                        BluetoothDevice::class.java,
                        BluetoothGattCharacteristic::class.java,
                        Boolean::class.javaPrimitiveType
                    )
                    ok = m2.invoke(server, device, ch, false) as Boolean
                } catch (e: Exception) {
                    Log.w(TAG, "legacy notify failed", e)
                }
            }
        }
        // 只打印前 10 次调用结果，用于排查 notify 发送是否成功
        if (notifyLogCount.getAndIncrement() < 10) {
            Log.i(TAG, "notifyCharacteristicChanged result=$ok device=${device.address}")
        }
    }

    @SuppressLint("MissingPermission")
    fun stop() {
        running = false
        timer?.cancel()
        timer = null
        try {
            advertiser?.stopAdvertising(advertiseCallback)
        } catch (e: Exception) {
            // ignore
        }
        try {
            gattServer?.close()
        } catch (e: Exception) {
            // ignore
        }
        gattServer = null
        client = null
    }

    @SuppressLint("MissingPermission")
    private fun startServer() {
        try {
            gattServer?.close()
        } catch (e: Exception) {
            // ignore
        }
        gattServer = bluetoothManager.openGattServer(context, gattCallback) ?: run {
            Log.e(TAG, "openGattServer failed")
            return
        }
        val service = BluetoothGattService(
            UUID.fromString(SERVICE_UUID),
            BluetoothGattService.SERVICE_TYPE_PRIMARY
        )
        val characteristic = BluetoothGattCharacteristic(
            UUID.fromString(CHAR_UUID),
            BluetoothGattCharacteristic.PROPERTY_READ or BluetoothGattCharacteristic.PROPERTY_NOTIFY,
            BluetoothGattCharacteristic.PERMISSION_READ
        )
        characteristic.addDescriptor(
            BluetoothGattDescriptor(
                UUID.fromString(CCCD_UUID),
                BluetoothGattDescriptor.PERMISSION_READ or BluetoothGattDescriptor.PERMISSION_WRITE
            )
        )
        characteristic.value = ControlPacket.encode(0f, 0f, 0f)
        service.addCharacteristic(characteristic)
        gattServer?.addService(service)
    }

    @SuppressLint("MissingPermission")
    private fun startAdvertising() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.LOLLIPOP) return
        val a = adapter ?: return
        if (!a.isMultipleAdvertisementSupported) {
            Log.w(TAG, "Multiple advertisement not supported")
            return
        }
        val adv = a.bluetoothLeAdvertiser ?: return
        val settings = AdvertiseSettings.Builder()
            .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY)
            .setTxPowerLevel(AdvertiseSettings.ADVERTISE_TX_POWER_HIGH)
            .setConnectable(true)
            .build()
        val data = AdvertiseData.Builder()
            .setIncludeDeviceName(true)
            .addServiceUuid(ParcelUuid(UUID.fromString(SERVICE_UUID)))
            .build()
        advertiser = adv
        adv.startAdvertising(settings, data, advertiseCallback)
    }
}
