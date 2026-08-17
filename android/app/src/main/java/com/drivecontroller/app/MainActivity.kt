package com.drivecontroller.app

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.WindowManager
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import com.drivecontroller.app.ble.BlePeripheral
import com.drivecontroller.app.net.TcpServer
import com.drivecontroller.app.sensor.SteeringTracker
import com.drivecontroller.app.ui.DriveView

class MainActivity : AppCompatActivity() {

    private lateinit var driveView: DriveView
    private lateinit var steeringTracker: SteeringTracker
    private lateinit var ble: BlePeripheral
    private lateinit var tcp: TcpServer

    @Volatile private var bleConnected = false
    @Volatile private var tcpConnected = false

    private val sensorManager by lazy {
        getSystemService(Context.SENSOR_SERVICE) as SensorManager
    }
    private var accelerometer: Sensor? = null
    private val mainHandler = Handler(Looper.getMainLooper())

    private val blePermissions = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        arrayOf(
            Manifest.permission.BLUETOOTH_SCAN,
            Manifest.permission.BLUETOOTH_ADVERTISE,
            Manifest.permission.BLUETOOTH_CONNECT
        )
    } else {
        arrayOf(Manifest.permission.BLUETOOTH, Manifest.permission.BLUETOOTH_ADMIN)
    }

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
            val granted = result.values.all { it }
            if (granted) {
                startAll()
            } else {
                Toast.makeText(this, "需要蓝牙权限才能与电脑连接", Toast.LENGTH_LONG).show()
            }
        }

    private val sendRunnable = object : Runnable {
        override fun run() {
            ble.send(driveView.steer, driveView.throttle, driveView.brake)
            tcp.send(driveView.steer, driveView.throttle, driveView.brake)
            mainHandler.postDelayed(this, SEND_INTERVAL_MS)
        }
    }

    private val sensorListener = object : SensorEventListener {
        override fun onSensorChanged(event: SensorEvent) {
            steeringTracker.update(event.values[0], event.values[1], event.values[2])
            driveView.setSteer(steeringTracker.steer)
            driveView.setTooHorizontal(steeringTracker.isTooHorizontal)
        }

        override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {
            // ignore
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        hideSystemUi()

        steeringTracker = SteeringTracker()
        driveView = DriveView(this)
        driveView.setCalibrationListener { steeringTracker.calibrate() }
        ble = BlePeripheral(this) { connected ->
            bleConnected = connected
            updateConnected()
        }
        tcp = TcpServer { connected ->
            tcpConnected = connected
            updateConnected()
        }
        setContentView(driveView)

        accelerometer = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
        requestBlePermissionsIfNeeded()
    }

    override fun onResume() {
        super.onResume()
        if (hasBlePermissions()) {
            registerSensor()
            mainHandler.post(sendRunnable)
        }
    }

    override fun onPause() {
        super.onPause()
        mainHandler.removeCallbacks(sendRunnable)
        sensorManager.unregisterListener(sensorListener)
    }

    override fun onDestroy() {
        super.onDestroy()
        mainHandler.removeCallbacks(sendRunnable)
        sensorManager.unregisterListener(sensorListener)
        ble.stop()
        tcp.stop()
    }

    private fun updateConnected() {
        val connected = bleConnected || tcpConnected
        mainHandler.post { driveView.setConnected(connected) }
    }

    private fun requestBlePermissionsIfNeeded() {
        val missing = blePermissions.filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            permissionLauncher.launch(missing.toTypedArray())
        } else {
            startAll()
        }
    }

    private fun hasBlePermissions(): Boolean =
        blePermissions.all { checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED }

    private fun startAll() {
        ble.start()
        tcp.start()
        registerSensor()
        mainHandler.post(sendRunnable)
    }

    private fun registerSensor() {
        accelerometer?.let {
            sensorManager.registerListener(sensorListener, it, SensorManager.SENSOR_DELAY_GAME)
        }
    }

    @Suppress("DEPRECATION")
    private fun hideSystemUi() {
        window.decorView.systemUiVisibility = (
            View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                or View.SYSTEM_UI_FLAG_FULLSCREEN
                or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
            )
        window.decorView.setOnSystemUiVisibilityChangeListener { visibility ->
            if (visibility and View.SYSTEM_UI_FLAG_FULLSCREEN == 0) {
                hideSystemUi()
            }
        }
    }

    companion object {
        private const val SEND_INTERVAL_MS = 20L
    }
}
