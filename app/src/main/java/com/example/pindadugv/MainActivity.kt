package com.example.pindadugv

import android.Manifest
import android.annotation.SuppressLint
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Rect
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Bundle
import android.os.Looper
import android.os.SystemClock
import android.view.InputDevice
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.ImageButton
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.core.view.isVisible
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import org.osmdroid.config.Configuration
import org.osmdroid.tileprovider.tilesource.OnlineTileSourceBase
import org.osmdroid.tileprovider.tilesource.XYTileSource
import org.osmdroid.util.GeoPoint
import org.osmdroid.util.MapTileIndex
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.CopyrightOverlay

class MainActivity : AppCompatActivity() {

    private lateinit var videoWebView: WebView
    private lateinit var etIpAddress: EditText
    private lateinit var btnConnect: Button
    private lateinit var txtStatus: TextView
    private lateinit var txtRemoteDebug: TextView
    private lateinit var joystickView: JoystickView
    private lateinit var btnFire: View
    private lateinit var btnSwitchCam: View

    private lateinit var avionicsView: AvionicsView
    private var currentHeading = 0f

    // UI Peta & Pop-Up
    private lateinit var mapView: MapView
    private lateinit var mapCardView: View
    private lateinit var btnOpenMap: Button
    private lateinit var btnCloseMap: Button
    private lateinit var btnControlMode: Button

    // Peta pakai posisi GPS HP (seperti app SJRC). UGV belum mengirim GPS sendiri,
    // jadi marker UGV ditaruh di posisi HP.
    private lateinit var btnMapMe: ImageButton
    private lateinit var btnMapLayer: ImageButton
    private lateinit var copyrightOverlay: CopyrightOverlay
    private lateinit var locationManager: LocationManager
    private lateinit var settings: SharedPreferences
    private var ugvPoint: GeoPoint? = null
    private var ugvAccuracyM = 0f
    private var lastGpsFixTime = 0L
    private var centeredOnPhone = false
    private var mapLayer = "sat"

    // Citra satelit Esri (sama seperti app SJRC). Urutan URL Esri: z/y/x
    private val satelliteTiles = object : OnlineTileSourceBase(
        "EsriWorldImagery", 0, 19, 256, ".jpg",
        arrayOf("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/"),
        "Imagery © Esri"
    ) {
        override fun getTileURLString(pMapTileIndex: Long): String =
            baseUrl + MapTileIndex.getZoom(pMapTileIndex) + "/" +
                MapTileIndex.getY(pMapTileIndex) + "/" + MapTileIndex.getX(pMapTileIndex)
    }

    // Peta jalan OpenStreetMap (server OSM France)
    private val streetTiles = XYTileSource(
        "OSMFrance", 0, 20, 256, ".png", arrayOf(
            "https://a.tile.openstreetmap.fr/osmfr/",
            "https://b.tile.openstreetmap.fr/osmfr/",
            "https://c.tile.openstreetmap.fr/osmfr/"
        ),
        "© OpenStreetMap contributors"
    )

    private val locationPermissionRequest =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
            if (result.values.any { it }) {
                startLocationUpdates()
            } else {
                Toast.makeText(this, "Location permission denied: the map can't show your position.", Toast.LENGTH_LONG).show()
            }
        }

    // UI Switch Gateway Starlink & 4G
    private lateinit var btnStarlink: Button
    private lateinit var btnModem4G: Button

    private lateinit var layoutGearButtons: View
    private lateinit var btnGearP: Button
    private lateinit var btnGearR: Button
    private lateinit var btnGearN: Button
    private lateinit var btnGearD: Button

    private var activeGear = "N"

    private var udpSocket: DatagramSocket? = null
    private var targetAddress: InetAddress? = null
    private val udpPort = 4210
    private val gatewayUdpPort = 5005
    private val udpScope = CoroutineScope(Dispatchers.IO.limitedParallelism(1))

    private var isJoystickHeld = false
    private var lastThrottle = 0
    private var lastSteering = 0
    private var joystickLoopJob: Job? = null

    private var lastCamTouchX = 0f
    private var lastCamTouchY = 0f
    private var isCamActive = false
    private var camPointerId = -1
    private var lastCamSendTime = 0L

    private val joyHitRect = Rect()
    private val fireHitRect = Rect()
    private val camSwitchHitRect = Rect()
    private val gearHitRect = Rect()
    private val mapHitRect = Rect()

    // Mode Kontrol & Data RC (Default Center PWM 1500)
    private var controlMode = "remote"
    private val rcChannels = FloatArray(20) { 1500f }

    // Variable State PWM (1000 - 2000) untuk Mode Virtual
    private var camStatePwm = 1000
    private var fireStatePwm = 1000
    private var camPanPwm = 1500
    private var camTiltPwm = 1500

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val osmConfig = Configuration.getInstance()
        val prefs = applicationContext.getSharedPreferences("${packageName}_preferences", MODE_PRIVATE)
        osmConfig.load(applicationContext, prefs)
        osmConfig.userAgentValue = packageName

        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val windowInsetsController = WindowCompat.getInsetsController(window, window.decorView)
        windowInsetsController.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        windowInsetsController.hide(WindowInsetsCompat.Type.systemBars())

        setContentView(R.layout.activity_main)

        videoWebView = findViewById(R.id.videoWebView)
        etIpAddress = findViewById(R.id.etIpAddress)
        btnConnect = findViewById(R.id.btnConnect)
        txtStatus = findViewById(R.id.txtStatus)
        txtRemoteDebug = findViewById(R.id.txtRemoteDebug)
        joystickView = findViewById(R.id.joystickView)
        btnFire = findViewById(R.id.btnFire)
        btnSwitchCam = findViewById(R.id.btnSwitchCam)
        avionicsView = findViewById(R.id.avionicsView)

        mapCardView = findViewById(R.id.mapCardView)
        btnOpenMap = findViewById(R.id.btnOpenMap)
        btnCloseMap = findViewById(R.id.btnCloseMap)
        btnControlMode = findViewById(R.id.btnControlMode)

        btnStarlink = findViewById(R.id.btnStarlink)
        btnModem4G = findViewById(R.id.btnModem4G)

        mapView = findViewById(R.id.mapView)
        btnMapMe = findViewById(R.id.btnMapMe)
        btnMapLayer = findViewById(R.id.btnMapLayer)
        locationManager = getSystemService(LOCATION_SERVICE) as LocationManager
        settings = getSharedPreferences("pindad_ugv", MODE_PRIVATE)

        mapView.setMultiTouchControls(true)
        mapView.setUseDataConnection(true)

        // Sebelum HP dapat posisi: tampilkan area default, marker UGV belum digambar
        mapView.controller.setZoom(18.0)
        mapView.controller.setCenter(DEFAULT_MAP_CENTER)

        // Atribusi sumber peta (Esri / OpenStreetMap) di pojok kiri bawah
        copyrightOverlay = CopyrightOverlay(this).apply { setTextSize(9) }
        applyMapLayer(settings.getString("map_layer", "sat") ?: "sat")

        val vehicleOverlay = object : org.osmdroid.views.overlay.Overlay() {
            private val paintCircle = android.graphics.Paint().apply {
                color = Color.parseColor("#00FF00")
                style = android.graphics.Paint.Style.FILL
                isAntiAlias = true
            }
            private val paintBorder = android.graphics.Paint().apply {
                color = Color.BLACK
                style = android.graphics.Paint.Style.STROKE
                strokeWidth = 4f
                isAntiAlias = true
            }
            private val paintHeading = android.graphics.Paint().apply {
                color = Color.BLACK
                style = android.graphics.Paint.Style.FILL
                isAntiAlias = true
            }
            private val paintAccuracy = android.graphics.Paint().apply {
                color = Color.parseColor("#3300FF00")
                style = android.graphics.Paint.Style.FILL
                isAntiAlias = true
            }

            override fun draw(canvas: android.graphics.Canvas, map: org.osmdroid.views.MapView, shadow: Boolean) {
                if (shadow) return
                val point = ugvPoint ?: return // belum ada posisi GPS HP
                val proj = map.projection
                val screenPts = android.graphics.Point()
                proj.toPixels(point, screenPts)

                val x = screenPts.x.toFloat()
                val y = screenPts.y.toFloat()
                val radius = 24f

                // Lingkaran akurasi GPS HP
                val accuracyPx = proj.metersToPixels(ugvAccuracyM)
                if (accuracyPx > radius) canvas.drawCircle(x, y, accuracyPx, paintAccuracy)

                canvas.drawCircle(x, y, radius, paintCircle)
                canvas.drawCircle(x, y, radius, paintBorder)

                canvas.save()
                canvas.rotate(currentHeading, x, y)
                val path = android.graphics.Path().apply {
                    moveTo(x, y - radius - 12f)
                    lineTo(x - 10f, y - 2f)
                    lineTo(x + 10f, y - 2f)
                    close()
                }
                canvas.drawPath(path, paintHeading)
                canvas.restore()
            }
        }

        mapView.overlays.add(vehicleOverlay)
        mapView.overlays.add(copyrightOverlay)
        mapView.invalidate()

        btnMapMe.setOnClickListener { centerOnPhone() }
        btnMapLayer.setOnClickListener { applyMapLayer(if (mapLayer == "sat") "street" else "sat") }

        // Minta izin lokasi untuk menampilkan posisi HP di peta
        if (!hasLocationPermission()) locationPermissionRequest.launch(LOCATION_PERMISSIONS)

        btnOpenMap.setOnClickListener {
            mapCardView.visibility = View.VISIBLE
            btnOpenMap.visibility = View.GONE
        }

        btnCloseMap.setOnClickListener {
            mapCardView.visibility = View.GONE
            btnOpenMap.visibility = View.VISIBLE
        }

        // Logika Tombol Gateway Switcher
        btnStarlink.setOnClickListener {
            btnStarlink.setTextColor(Color.parseColor("#00FF00"))
            btnModem4G.setTextColor(Color.parseColor("#FFFFFF"))
            sendGatewaySwitchCommand("starlink")
        }

        btnModem4G.setOnClickListener {
            btnModem4G.setTextColor(Color.parseColor("#00FF00"))
            btnStarlink.setTextColor(Color.parseColor("#FFFFFF"))
            sendGatewaySwitchCommand("4g")
        }

        // Logika Tombol Pilihan Mode Kontrol (Remote / Virtual)
        btnControlMode.setOnClickListener {
            isJoystickHeld = false
            joystickLoopJob?.cancel()
            lastThrottle = 0
            lastSteering = 0

            if (controlMode == "remote") {
                controlMode = "virtual"
                btnControlMode.text = "MODE: VIRTUAL"
                btnControlMode.setTextColor(Color.parseColor("#00B0FF"))
                txtRemoteDebug.text = "Remote Debug: (Mode Virtual Aktif)"
            } else {
                controlMode = "remote"
                btnControlMode.text = "MODE: REMOTE"
                btnControlMode.setTextColor(Color.parseColor("#00FF00"))
                txtRemoteDebug.text = "Remote Debug: (Menunggu Input...)"
            }
        }

        layoutGearButtons = findViewById(R.id.layoutGearButtons)
        btnGearP = findViewById(R.id.btnGearP)
        btnGearR = findViewById(R.id.btnGearR)
        btnGearN = findViewById(R.id.btnGearN)
        btnGearD = findViewById(R.id.btnGearD)

        updateGearButtonUI("N")
        setupWebView()
        setupCameraTouchDirectlyOnWebView()

        btnConnect.setOnClickListener {
            val ip = etIpAddress.text.toString().trim()
            if (ip.isNotEmpty()) {
                connectToUgv(ip)
            }
        }

        joystickView.onJoystickMoved = { throttle, steering ->
            if (controlMode == "virtual") {
                val isChanged = (lastThrottle != throttle || lastSteering != steering)
                lastThrottle = throttle
                lastSteering = steering

                val simPitch = throttle * 0.4f
                val simRoll = steering * 0.45f
                currentHeading += (steering * 0.025f)
                if (currentHeading >= 360f) currentHeading -= 360f
                if (currentHeading < 0f) currentHeading += 360f

                avionicsView.setInstrumentData(simPitch, simRoll, currentHeading)
                mapView.invalidate()

                if (throttle == 0 && steering == 0) {
                    isJoystickHeld = false
                    joystickLoopJob?.cancel()
                    avionicsView.setInstrumentData(0f, 0f, currentHeading)
                    sendVirtualPwmCommand()
                } else {
                    if (isChanged) {
                        sendVirtualPwmCommand()
                    }
                    if (!isJoystickHeld) {
                        isJoystickHeld = true
                        startJoystickTransmitLoop()
                    }
                }
            }
        }

        btnFire.setOnTouchListener { view, motionEvent ->
            if (controlMode == "virtual") {
                when (motionEvent.action) {
                    MotionEvent.ACTION_DOWN -> {
                        view.performClick()
                        view.alpha = 0.7f
                        fireStatePwm = 2000 // Channel 8 = 2000 (Tembak)
                        sendVirtualPwmCommand()
                        true
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                        view.alpha = 1.0f
                        fireStatePwm = 1000 // Channel 8 = 1000 (Tidak ditekan)
                        sendVirtualPwmCommand()
                        true
                    }
                    else -> false
                }
            } else {
                false
            }
        }

        btnSwitchCam.setOnClickListener {
            if (controlMode == "virtual") {
                camStatePwm = if (camStatePwm == 1000) 2000 else 1000 // Channel 9 = Toggle 1000 / 2000
                sendVirtualPwmCommand()
            }
        }

        btnGearP.setOnClickListener { if (controlMode == "virtual") { updateGearButtonUI("P"); sendVirtualPwmCommand() } }
        btnGearR.setOnClickListener { if (controlMode == "virtual") { updateGearButtonUI("R"); sendVirtualPwmCommand() } }
        btnGearN.setOnClickListener { if (controlMode == "virtual") { updateGearButtonUI("N"); sendVirtualPwmCommand() } }
        btnGearD.setOnClickListener { if (controlMode == "virtual") { updateGearButtonUI("D"); sendVirtualPwmCommand() } }
    }

    private fun isGamepadDevice(event: MotionEvent): Boolean {
        val device = event.device ?: return false
        val sources = device.sources
        val name = device.name ?: ""
        return (sources and InputDevice.SOURCE_JOYSTICK == InputDevice.SOURCE_JOYSTICK ||
                sources and InputDevice.SOURCE_GAMEPAD == InputDevice.SOURCE_GAMEPAD ||
                name.contains("RadioMaster", ignoreCase = true) ||
                name.contains("TX16S", ignoreCase = true))
    }

    override fun dispatchGenericMotionEvent(event: MotionEvent): Boolean {
        if (controlMode == "remote" && isGamepadDevice(event)) {
            if (event.action == MotionEvent.ACTION_MOVE) {
                val sb = StringBuilder("CH: ")
                val ranges = event.device?.motionRanges

                if (ranges != null) {
                    val sortedRanges = ranges.sortedBy { it.axis }
                    for (range in sortedRanges) {
                        val axisCode = range.axis
                        var adjustedValue = event.getAxisValue(axisCode)

                        if (axisCode == MotionEvent.AXIS_THROTTLE ||
                            axisCode == MotionEvent.AXIS_GAS ||
                            axisCode == MotionEvent.AXIS_BRAKE ||
                            axisCode == MotionEvent.AXIS_LTRIGGER ||
                            axisCode == MotionEvent.AXIS_RTRIGGER) {
                            adjustedValue = (adjustedValue * 2.0f) - 1.0f
                        }

                        // Konversi nilai -1.0 s/d 1.0 ke format PWM 1000 s/d 2000
                        val pwmValue = 1500f + (adjustedValue * 500f)

                        val chName = when (axisCode) {
                            MotionEvent.AXIS_X -> "CH1(X)"
                            MotionEvent.AXIS_Y -> "CH2(Y)"
                            MotionEvent.AXIS_Z -> "CH3(Z)"
                            MotionEvent.AXIS_RX -> "CH4(RX)"
                            MotionEvent.AXIS_RY -> "CH5(RY)"
                            MotionEvent.AXIS_RZ -> "CH6(RZ)"
                            MotionEvent.AXIS_HAT_X -> "HatX"
                            MotionEvent.AXIS_HAT_Y -> "HatY"
                            MotionEvent.AXIS_LTRIGGER -> "CH9(LTrig)"
                            MotionEvent.AXIS_RTRIGGER -> "CH10(RTrig)"
                            MotionEvent.AXIS_THROTTLE -> "CH7(Thr19)"
                            MotionEvent.AXIS_RUDDER -> "CH8(Rud20)"
                            MotionEvent.AXIS_WHEEL -> "CH13(Whl21)"
                            MotionEvent.AXIS_GAS -> "CH14(Gas)"
                            MotionEvent.AXIS_BRAKE -> "CH15(Brk)"
                            MotionEvent.AXIS_GENERIC_1 -> "CH16(G1)"
                            MotionEvent.AXIS_GENERIC_2 -> "CH17(G2)"
                            MotionEvent.AXIS_GENERIC_3 -> "CH18(G3)"
                            MotionEvent.AXIS_GENERIC_4 -> "CH19(G4)"
                            else -> "EXT_$axisCode"
                        }

                        val displayPct = (adjustedValue * 100).toInt()
                        sb.append("$chName:$displayPct% ")

                        when (axisCode) {
                            MotionEvent.AXIS_X -> rcChannels[0] = pwmValue
                            MotionEvent.AXIS_Y -> rcChannels[1] = pwmValue
                            MotionEvent.AXIS_Z -> rcChannels[2] = pwmValue
                            MotionEvent.AXIS_RX -> rcChannels[3] = pwmValue
                            MotionEvent.AXIS_RY -> rcChannels[4] = pwmValue
                            MotionEvent.AXIS_RZ -> rcChannels[5] = pwmValue
                            MotionEvent.AXIS_THROTTLE -> rcChannels[6] = pwmValue
                            MotionEvent.AXIS_RUDDER -> rcChannels[7] = pwmValue
                            MotionEvent.AXIS_LTRIGGER -> rcChannels[8] = pwmValue
                            MotionEvent.AXIS_RTRIGGER -> rcChannels[9] = pwmValue
                            MotionEvent.AXIS_GAS -> rcChannels[10] = pwmValue
                            MotionEvent.AXIS_BRAKE -> rcChannels[11] = pwmValue
                            MotionEvent.AXIS_WHEEL -> rcChannels[12] = pwmValue
                            MotionEvent.AXIS_HAT_X -> rcChannels[13] = pwmValue
                            MotionEvent.AXIS_HAT_Y -> rcChannels[14] = pwmValue
                            MotionEvent.AXIS_GENERIC_1 -> rcChannels[15] = pwmValue
                            MotionEvent.AXIS_GENERIC_2 -> rcChannels[16] = pwmValue
                            MotionEvent.AXIS_GENERIC_3 -> rcChannels[17] = pwmValue
                            MotionEvent.AXIS_GENERIC_4 -> rcChannels[18] = pwmValue
                        }
                    }
                }

                val debugText = sb.toString()
                runOnUiThread {
                    txtRemoteDebug.text = debugText
                }

                val rawThrottleAxis = event.getAxisValue(MotionEvent.AXIS_Y)
                val rawSteeringAxis = event.getAxisValue(MotionEvent.AXIS_Z)
                val throttle = (-rawThrottleAxis * 100).toInt().coerceIn(-100, 100)
                val steering = (rawSteeringAxis * 100).toInt().coerceIn(-100, 100)

                val isChanged = (lastThrottle != throttle || lastSteering != steering)
                lastThrottle = throttle
                lastSteering = steering

                val simPitch = throttle * 0.4f
                val simRoll = steering * 0.45f
                currentHeading += (steering * 0.025f)
                if (currentHeading >= 360f) currentHeading -= 360f
                if (currentHeading < 0f) currentHeading += 360f

                avionicsView.setInstrumentData(simPitch, simRoll, currentHeading)
                mapView.invalidate()

                val remotePayload = "R|" + rcChannels.joinToString(",") { it.toInt().toString() } + "\n"

                if (throttle == 0 && steering == 0) {
                    isJoystickHeld = false
                    joystickLoopJob?.cancel()
                    avionicsView.setInstrumentData(0f, 0f, currentHeading)
                    sendUdpCommand(remotePayload)
                } else {
                    if (isChanged) {
                        sendUdpCommand(remotePayload)
                    }
                    if (!isJoystickHeld) {
                        isJoystickHeld = true
                        startJoystickTransmitLoop()
                    }
                }
                return true
            }
        }
        return super.dispatchGenericMotionEvent(event)
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        val device = event.device
        if (controlMode == "remote" && device != null && (device.sources and InputDevice.SOURCE_GAMEPAD == InputDevice.SOURCE_GAMEPAD ||
                    device.name.contains("RadioMaster", ignoreCase = true))) {

            val keyCode = event.keyCode
            val action = event.action

            val switchName = when (keyCode) {
                KeyEvent.KEYCODE_BUTTON_L1 -> "Switch L1 (SA/SB/SC)"
                KeyEvent.KEYCODE_BUTTON_R1 -> "Switch R1 (SA/SB/SC)"
                KeyEvent.KEYCODE_BUTTON_L2 -> "Switch L2"
                KeyEvent.KEYCODE_BUTTON_R2 -> "Switch R2"
                KeyEvent.KEYCODE_BUTTON_X -> "Switch S1 (X)"
                KeyEvent.KEYCODE_BUTTON_Y -> "Switch S2 (Y)"
                KeyEvent.KEYCODE_BUTTON_A -> "Button A (Fire)"
                KeyEvent.KEYCODE_BUTTON_B -> "Button B"
                KeyEvent.KEYCODE_BUTTON_C -> "Button C"
                KeyEvent.KEYCODE_BUTTON_Z -> "Button Z"
                KeyEvent.KEYCODE_DPAD_UP -> "DPAD Up"
                KeyEvent.KEYCODE_DPAD_DOWN -> "DPAD Down"
                KeyEvent.KEYCODE_DPAD_LEFT -> "DPAD Left"
                KeyEvent.KEYCODE_DPAD_RIGHT -> "DPAD Right"
                else -> "Key Code: $keyCode"
            }

            val stateStr = if (action == KeyEvent.ACTION_DOWN) "DITEKAN" else "DILEPAS"
            val debugText = "TOMBOL/SWITCH: $switchName = $stateStr"

            runOnUiThread {
                txtRemoteDebug.text = debugText
            }

            // Tombol Switch F (Button A) dipetakan ke Channel 9 (rcChannels[8])
            val bit = if (action == KeyEvent.ACTION_DOWN) 2000f else 1000f
            if (keyCode == KeyEvent.KEYCODE_BUTTON_A) {
                rcChannels[8] = bit
                sendUdpCommand("R|" + rcChannels.joinToString(",") { it.toInt().toString() } + "\n")
                return true
            }
            return true
        }
        return super.dispatchKeyEvent(event)
    }

    private fun startJoystickTransmitLoop() {
        joystickLoopJob?.cancel()
        joystickLoopJob = CoroutineScope(Dispatchers.IO).launch {
            while (isJoystickHeld) {
                delay(30)
                if (isJoystickHeld) {
                    if (controlMode == "virtual") {
                        sendVirtualPwmCommand()
                    } else {
                        sendUdpCommand("R|" + rcChannels.joinToString(",") { it.toInt().toString() } + "\n")
                    }
                }
            }
        }
    }

    private fun updateGearButtonUI(selectedGear: String) {
        activeGear = selectedGear
        val activeColor = Color.parseColor("#00FF00")
        val inactiveColor = Color.parseColor("#333333")
        val textActive = Color.parseColor("#000000")
        val textInactive = Color.parseColor("#FFFFFF")

        val buttons = mapOf("P" to btnGearP, "R" to btnGearR, "N" to btnGearN, "D" to btnGearD)
        buttons.forEach { (gear, btn) ->
            if (gear == selectedGear) {
                btn.setBackgroundColor(activeColor)
                btn.setTextColor(textActive)
            } else {
                btn.setBackgroundColor(inactiveColor)
                btn.setTextColor(textInactive)
            }
        }
    }

    // Fungsi Konversi Nilai Virtual ke Format PWM 1000 - 2000 Us
    private fun sendVirtualPwmCommand() {
        val virtualPwm = IntArray(20) { 1500 }

        val throttlePwm = 1500 + (lastThrottle * 5)
        val steeringPwm = 1500 + (lastSteering * 5)

        when (activeGear) {
            "D", "R" -> {
                virtualPwm[0] = steeringPwm   // CH1: Steering saat D/R
                virtualPwm[1] = throttlePwm   // CH2: Throttle saat D/R
                virtualPwm[2] = 1500          // CH3 neutral
                virtualPwm[3] = 1500          // CH4 neutral
            }
            "P" -> {
                virtualPwm[0] = 1500          // CH1 neutral
                virtualPwm[1] = 1500          // CH2 neutral
                virtualPwm[2] = throttlePwm   // CH3: Throttle saat Park
                virtualPwm[3] = steeringPwm   // CH4: Steering saat Park
            }
            else -> {
                virtualPwm[0] = 1500
                virtualPwm[1] = 1500
                virtualPwm[2] = 1500
                virtualPwm[3] = 1500
            }
        }

        virtualPwm[4] = camTiltPwm
        virtualPwm[5] = camPanPwm

        virtualPwm[6] = when (activeGear) {
            "R" -> 1000
            "N" -> 1500
            "D" -> 2000
            else -> 1500
        }

        virtualPwm[7] = fireStatePwm
        virtualPwm[8] = camStatePwm

        val payload = "V|" + virtualPwm.joinToString(",") + "\n"
        sendUdpCommand(payload)
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun setupCameraTouchDirectlyOnWebView() {
        videoWebView.setOnTouchListener { _, event ->
            if (controlMode != "virtual") return@setOnTouchListener false

            val actionIndex = event.actionIndex
            val pointerId = event.getPointerId(actionIndex)
            val x = event.getX(actionIndex)
            val y = event.getY(actionIndex)
            val touchX = x.toInt()
            val touchY = y.toInt()

            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> {
                    joystickView.getGlobalVisibleRect(joyHitRect)
                    btnFire.getGlobalVisibleRect(fireHitRect)
                    btnSwitchCam.getGlobalVisibleRect(camSwitchHitRect)
                    layoutGearButtons.getGlobalVisibleRect(gearHitRect)

                    var insideMapArea = false
                    if (mapCardView.isVisible) {
                        mapCardView.getGlobalVisibleRect(mapHitRect)
                        insideMapArea = mapHitRect.contains(touchX, touchY)
                    }

                    val openMapHitRect = Rect()
                    var insideOpenMapBtn = false
                    if (btnOpenMap.isVisible) {
                        btnOpenMap.getGlobalVisibleRect(openMapHitRect)
                        insideOpenMapBtn = openMapHitRect.contains(touchX, touchY)
                    }

                    val starlinkHitRect = Rect()
                    var insideStarlinkBtn = false
                    if (::btnStarlink.isInitialized && btnStarlink.visibility == View.VISIBLE) {
                        btnStarlink.getGlobalVisibleRect(starlinkHitRect)
                        insideStarlinkBtn = starlinkHitRect.contains(touchX, touchY)
                    }

                    val modem4gHitRect = Rect()
                    var insideModem4gBtn = false
                    if (::btnModem4G.isInitialized && btnModem4G.visibility == View.VISIBLE) {
                        btnModem4G.getGlobalVisibleRect(modem4gHitRect)
                        insideModem4gBtn = modem4gHitRect.contains(touchX, touchY)
                    }

                    val controlModeHitRect = Rect()
                    var insideControlModeBtn = false
                    if (::btnControlMode.isInitialized && btnControlMode.visibility == View.VISIBLE) {
                        btnControlMode.getGlobalVisibleRect(controlModeHitRect)
                        insideControlModeBtn = controlModeHitRect.contains(touchX, touchY)
                    }

                    val debugTextHitRect = Rect()
                    var insideDebugText = false
                    if (::txtRemoteDebug.isInitialized) {
                        txtRemoteDebug.getGlobalVisibleRect(debugTextHitRect)
                        insideDebugText = debugTextHitRect.contains(touchX, touchY)
                    }

                    val insideControls = joyHitRect.contains(touchX, touchY) ||
                            fireHitRect.contains(touchX, touchY) ||
                            camSwitchHitRect.contains(touchX, touchY) ||
                            gearHitRect.contains(touchX, touchY) ||
                            insideMapArea || insideOpenMapBtn || insideStarlinkBtn || insideModem4gBtn || insideControlModeBtn || insideDebugText

                    if (!insideControls && !isCamActive) {
                        isCamActive = true
                        camPointerId = pointerId
                        lastCamTouchX = x
                        lastCamTouchY = y
                    }
                }

                MotionEvent.ACTION_MOVE -> {
                    if (isCamActive) {
                        val pIdx = event.findPointerIndex(camPointerId)
                        if (pIdx != -1) {
                            val curX = event.getX(pIdx)
                            val curY = event.getY(pIdx)
                            val dx = (curX - lastCamTouchX).toInt()
                            val dy = (curY - lastCamTouchY).toInt()

                            val now = System.currentTimeMillis()
                            if (now - lastCamSendTime >= 35L) {
                                if (dx != 0 || dy != 0) {
                                    camPanPwm = (camPanPwm + (dx * 5)).coerceIn(1000, 2000)
                                    camTiltPwm = (camTiltPwm - (dy * 5)).coerceIn(1000, 2000)

                                    sendVirtualPwmCommand()
                                    lastCamTouchX = curX
                                    lastCamTouchY = curY
                                    lastCamSendTime = now
                                }
                            }
                        }
                    }
                }

                MotionEvent.ACTION_UP, MotionEvent.ACTION_POINTER_UP, MotionEvent.ACTION_CANCEL -> {
                    if (pointerId == camPointerId) {
                        isCamActive = false
                        camPointerId = -1
                    }
                }
            }
            true
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
        videoWebView.setLayerType(View.LAYER_TYPE_HARDWARE, null)
        videoWebView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            loadWithOverviewMode = true
            useWideViewPort = true
            cacheMode = WebSettings.LOAD_NO_CACHE
            allowFileAccess = false
            allowContentAccess = false
        }

        videoWebView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                val cssOverride = """
            javascript:(function() {
                var style = document.createElement('style');
                style.innerHTML = 'body, html { margin: 0; padding: 0; width: 100vw; height: 100vh; overflow: hidden; background: #000; }' +
                                  'video { position: fixed; top: 0; left: 0; width: 100vw !important; height: 100vh !important; object-fit: fill !important; }';
                document.head.appendChild(style);
            })()
        """.trimIndent()
                view?.loadUrl(cssOverride)
            }
        }
        videoWebView.webChromeClient = WebChromeClient()
    }

    private fun connectToUgv(ip: String) {
        txtStatus.text = "CONNECTING WEBRTC..."
        val streamUrl = "http://$ip:8889/cctv/"
        videoWebView.loadUrl(streamUrl)

        CoroutineScope(Dispatchers.IO).launch {
            try {
                if (udpSocket == null || udpSocket!!.isClosed) {
                    udpSocket = DatagramSocket().apply {
                        sendBufferSize = 1024
                    }
                }
                targetAddress = InetAddress.getByName(ip)
                runOnUiThread {
                    txtStatus.text = "CONNECTED TO $ip"
                }
            } catch (e: Exception) {
                e.printStackTrace()
            }
        }
    }

    private fun sendGatewaySwitchCommand(provider: String) {
        val target = targetAddress ?: return
        val jsonPayload = "{\"action\":\"switch_gateway\",\"provider\":\"$provider\"}"
        udpScope.launch {
            try {
                if (udpSocket == null || udpSocket!!.isClosed) {
                    udpSocket = DatagramSocket().apply {
                        sendBufferSize = 1024
                    }
                }
                val buffer = jsonPayload.toByteArray()
                val packet = DatagramPacket(buffer, buffer.size, target, gatewayUdpPort)
                udpSocket?.send(packet)
            } catch (e: Exception) {
                e.printStackTrace()
            }
        }
    }

    private fun sendUdpCommand(command: String) {
        val finalCommand = if (command.startsWith("V|") || command.startsWith("R|")) {
            command
        } else {
            "V|$command"
        }
        val target = targetAddress ?: return
        udpScope.launch {
            try {
                if (udpSocket == null || udpSocket!!.isClosed) {
                    udpSocket = DatagramSocket().apply {
                        sendBufferSize = 1024
                    }
                }
                val buffer = finalCommand.toByteArray()
                val packet = DatagramPacket(buffer, buffer.size, target, udpPort)
                udpSocket?.send(packet)
            } catch (e: Exception) {
                e.printStackTrace()
            }
        }
    }

    // ---------------- Peta: posisi GPS HP & jenis peta (seperti app SJRC) ----------------

    private fun applyMapLayer(layer: String) {
        mapLayer = if (layer == "street") "street" else "sat"
        val source = if (mapLayer == "sat") satelliteTiles else streetTiles
        mapView.setTileSource(source)
        if (mapView.zoomLevelDouble > source.maximumZoomLevel) {
            mapView.controller.setZoom(source.maximumZoomLevel.toDouble())
        }
        // Teks atribusi: putih di atas citra satelit, gelap di atas peta jalan
        copyrightOverlay.setTextColor(if (mapLayer == "sat") Color.WHITE else Color.DKGRAY)
        settings.edit().putString("map_layer", mapLayer).apply()
        mapView.invalidate()
    }

    private fun hasLocationPermission(): Boolean =
        checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED ||
            checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED

    private val locationListener = object : LocationListener {
        override fun onLocationChanged(location: Location) {
            val now = SystemClock.elapsedRealtime()
            if (location.provider == LocationManager.GPS_PROVIDER) {
                lastGpsFixTime = now
            } else if (lastGpsFixTime != 0L && now - lastGpsFixTime < 10_000L) {
                return // Masih ada fix GPS baru: abaikan posisi network yang kurang akurat
            }
            updatePhonePosition(location)
        }

        // Wajib di-override untuk Android 8-10 (di versi itu belum ada implementasi default)
        @Deprecated("Deprecated in Java")
        override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
        override fun onProviderEnabled(provider: String) {}
        override fun onProviderDisabled(provider: String) {}
    }

    private fun updatePhonePosition(location: Location) {
        val point = GeoPoint(location.latitude, location.longitude)
        ugvPoint = point
        ugvAccuracyM = if (location.hasAccuracy()) location.accuracy else 0f
        if (!centeredOnPhone) {
            centeredOnPhone = true
            mapView.controller.setCenter(point)
        }
        mapView.invalidate()
    }

    @SuppressLint("MissingPermission") // sudah dicek lewat hasLocationPermission()
    private fun startLocationUpdates() {
        if (!hasLocationPermission()) return
        val providers = listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)
            .filter { it in locationManager.allProviders }

        // Posisi terakhir yang diketahui, supaya peta langsung di lokasi HP
        if (ugvPoint == null) {
            providers.mapNotNull { runCatching { locationManager.getLastKnownLocation(it) }.getOrNull() }
                .maxByOrNull { it.time }
                ?.let { updatePhonePosition(it) }
        }
        // Update tiap 1 detik; provider yang sedang mati akan mulai kirim saat dinyalakan
        for (provider in providers) {
            runCatching {
                locationManager.requestLocationUpdates(provider, 1000L, 0f, locationListener, Looper.getMainLooper())
            }
        }
    }

    private fun stopLocationUpdates() {
        locationManager.removeUpdates(locationListener)
    }

    private fun centerOnPhone() {
        val point = ugvPoint
        when {
            !hasLocationPermission() -> locationPermissionRequest.launch(LOCATION_PERMISSIONS)
            point == null -> Toast.makeText(this, "Phone position not available yet (GPS off or no signal).", Toast.LENGTH_SHORT).show()
            else -> {
                if (mapView.zoomLevelDouble < 18.0) mapView.controller.setZoom(18.0)
                mapView.controller.animateTo(point)
            }
        }
    }

    override fun onResume() {
        super.onResume()
        mapView.onResume()
        startLocationUpdates()
    }

    override fun onPause() {
        super.onPause()
        mapView.onPause()
        stopLocationUpdates()
    }

    override fun onDestroy() {
        super.onDestroy()
        joystickLoopJob?.cancel()
        videoWebView.destroy()
        udpSocket?.close()
    }

    companion object {
        // Area awal peta sebelum HP dapat posisi GPS (lokasi uji sebelumnya)
        private val DEFAULT_MAP_CENTER = GeoPoint(-6.9267, 107.6450)
        private val LOCATION_PERMISSIONS = arrayOf(
            Manifest.permission.ACCESS_FINE_LOCATION,
            Manifest.permission.ACCESS_COARSE_LOCATION
        )
    }
}