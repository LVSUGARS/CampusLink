package com.lvsugars.campuslink

import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

class CampusTileService : TileService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onStartListening() {
        super.onStartListening()
        refreshTile(manualRepair = false)
    }

    override fun onClick() {
        super.onClick()
        setTile(Tile.STATE_ACTIVE, "认证中…")
        refreshTile(manualRepair = true)
    }

    private fun refreshTile(manualRepair: Boolean) {
        scope.launch {
            val engine = CampusNetworkEngine(this@CampusTileService)
            val snap = engine.probe(manualRepair = manualRepair, checkOnly = !manualRepair)
            val state = when {
                snap.internetStatus == "可访问" -> Tile.STATE_ACTIVE
                !snap.wifi.connected -> Tile.STATE_UNAVAILABLE
                else -> Tile.STATE_INACTIVE
            }
            val sub = when {
                snap.internetStatus == "可访问" && snap.route.vpnActive -> "畅通 · VPN"
                snap.internetStatus == "可访问" -> "已联网"
                snap.portalStatus == "未认证" -> "待认证"
                !snap.wifi.connected -> "无 Wi-Fi"
                else -> snap.headline
            }
            setTile(state, sub)
        }
    }

    private fun setTile(state: Int, subtitle: String) {
        val tile = qsTile ?: return
        tile.state = state
        val language = Language.of(applicationContext)
        tile.label = if (language.english) "CampusLink" else "校园网"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tile.subtitle = language.text(subtitle)
        }
        tile.updateTile()
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}
