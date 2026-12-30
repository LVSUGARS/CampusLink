package com.lvsugars.campuslink

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

class CampusGuardianService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var engine: CampusNetworkEngine
    private lateinit var store: SecureStore
    private lateinit var cm: ConnectivityManager
    private var lastAlertText = ""
    private var registered = false

    private val wifiCallback = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) {
            triggerProbe()
        }

        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                triggerProbe()
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        engine = CampusNetworkEngine(this)
        store = SecureStore(this)
        cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        createChannels()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        val notification = buildStatusNotification("后台守护中 · 等待校园 Wi-Fi")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(STATUS_NOTIFY_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(STATUS_NOTIFY_ID, notification)
        }
        registerWifiWatcher()
        triggerProbe(manualRepair = intent?.action == ACTION_RECONNECT)
        return START_STICKY
    }

    private fun registerWifiWatcher() {
        if (registered) return
        val req = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .build()
        try {
            cm.registerNetworkCallback(req, wifiCallback)
            registered = true
        } catch (_: Exception) {
        }
    }

    private fun triggerProbe(manualRepair: Boolean = false) {
        scope.launch {
            val snap = engine.probe(manualRepair = manualRepair, checkOnly = false)
            updateNotification("${snap.headline} · ${snap.checkedAt}")
            val cfg = store.loadConfig()
            val needsUser = snap.tone == "danger" || snap.pausedReason.isNotEmpty()
            if (!needsUser) {
                lastAlertText = ""
            } else if (cfg.notifyOnFailure && snap.message != lastAlertText) {
                lastAlertText = snap.message
                sendAlertNotification(snap.headline, snap.message)
            }
        }
    }

    private val language by lazy { Language.of(applicationContext) }
    private fun createChannels() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_STATUS, language.text("后台守护状态"), NotificationManager.IMPORTANCE_LOW).apply {
                description = language.text("显示校园网后台自动认证守护状态")
                setShowBadge(false)
            }
        )
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_ALERT, language.text("认证异常提醒"), NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = language.text("仅在认证被拒或自动恢复失败需要处理时通知")
            }
        )
    }

    private fun buildStatusNotification(text: String): Notification {
        val openIntent = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val reconnectIntent = PendingIntent.getService(
            this, 1, Intent(this, CampusGuardianService::class.java).setAction(ACTION_RECONNECT),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        return NotificationCompat.Builder(this, CHANNEL_STATUS)
            .setSmallIcon(R.drawable.ic_tile_campus)
            .setContentTitle(language.text("CampusLink 校园网守护"))
            .setContentText(language.text(text))
            .setOngoing(true)
            .setContentIntent(openIntent)
            .addAction(0, language.text("立即重连"), reconnectIntent)
            .build()
    }

    private fun updateNotification(text: String) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(STATUS_NOTIFY_ID, buildStatusNotification(text))
    }

    private fun sendAlertNotification(title: String, body: String) {
        val openIntent = PendingIntent.getActivity(
            this, 2, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val note = NotificationCompat.Builder(this, CHANNEL_ALERT)
            .setSmallIcon(R.drawable.ic_tile_campus)
            .setContentTitle(language.text("校园网需要处理") + " · " + language.text(title))
            .setContentText(language.text(body))
            .setStyle(NotificationCompat.BigTextStyle().bigText(language.text(body)))
            .setAutoCancel(true)
            .setContentIntent(openIntent)
            .build()
        nm.notify(ALERT_NOTIFY_ID, note)
    }

    override fun onDestroy() {
        if (registered) {
            runCatching { cm.unregisterNetworkCallback(wifiCallback) }
            registered = false
        }
        scope.cancel()
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val ACTION_START = "com.lvsugars.campuslink.START"
        const val ACTION_STOP = "com.lvsugars.campuslink.STOP"
        const val ACTION_RECONNECT = "com.lvsugars.campuslink.RECONNECT"
        private const val CHANNEL_STATUS = "campus_guardian_status"
        private const val CHANNEL_ALERT = "campus_guardian_alert"
        private const val STATUS_NOTIFY_ID = 1001
        private const val ALERT_NOTIFY_ID = 1002

        fun start(context: Context) {
            val intent = Intent(context, CampusGuardianService::class.java).setAction(ACTION_START)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, CampusGuardianService::class.java))
        }
    }
}
