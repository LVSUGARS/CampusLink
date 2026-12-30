package com.lvsugars.campuslink

import android.net.TrafficStats
import android.os.SystemClock
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.findViewTreeLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.util.Locale

internal data class TrafficRate(val time: Long, val down: Float, val up: Float)

internal data class TrafficCounters(val time: Long, val rx: Long, val tx: Long) {
    fun since(previous: TrafficCounters): TrafficRate? {
        val ms = time - previous.time
        if (ms <= 0 || previous.rx < 0 || previous.tx < 0 || rx < previous.rx || tx < previous.tx) return null
        return TrafficRate(time, (rx - previous.rx) * 1000f / ms, (tx - previous.tx) * 1000f / ms)
    }
}

private fun rateText(bytes: Float?) = when {
    bytes == null -> "—"
    bytes < 1024 -> bytes.toInt().toString() + " B/s"
    bytes < 1024 * 1024 -> String.format(Locale.ROOT, "%.1f KB/s", bytes / 1024)
    else -> String.format(Locale.ROOT, "%.2f MB/s", bytes / (1024 * 1024))
}

@Composable
internal fun LiveTraffic() {
    val owner = LocalView.current.findViewTreeLifecycleOwner()
    val samples = remember { mutableStateListOf<TrafficRate>() }
    var unavailable by remember { mutableStateOf(false) }
    var seconds by rememberSaveable { mutableIntStateOf(20) }
    LaunchedEffect(owner) {
        owner?.lifecycle?.repeatOnLifecycle(Lifecycle.State.STARTED) {
            var previous: TrafficCounters? = null
            samples.clear()
            while (true) {
                val current = withContext(Dispatchers.IO) {
                    TrafficCounters(SystemClock.elapsedRealtime(), TrafficStats.getTotalRxBytes(), TrafficStats.getTotalTxBytes())
                }
                unavailable = current.rx < 0 || current.tx < 0
                val rate = previous?.let { current.since(it) }
                if (rate == null) samples.clear() else samples.add(rate)
                while (samples.isNotEmpty() && current.time - samples.first().time > 60_000) samples.removeAt(0)
                previous = current
                delay(1000)
            }
        }
    }

    val latest = samples.lastOrNull()
    val end = latest?.time ?: 0L
    val window = seconds * 1000L
    val points = samples.filter { end - it.time <= window }
    val peak = points.maxOfOrNull { maxOf(it.down, it.up) }?.coerceAtLeast(1024f) ?: 1024f
    val colors = MaterialTheme.colorScheme
    Sheet("实时流量") {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(ui("全设备流量"), Modifier.weight(1f), fontSize = 12.sp, color = colors.onSurfaceVariant)
            for (duration in listOf(20, 60)) {
                FilterChip(seconds == duration, { seconds = duration }, { Text(ui(if (duration == 20) "20 秒" else "60 秒")) })
            }
        }
        Row(Modifier.fillMaxWidth()) {
            for (download in listOf(true, false)) {
                val color = if (download) colors.primary else colors.secondary
                Column(Modifier.weight(1f)) {
                    Text(if (download) "↓ " + ui("下载") else "↑ " + ui("上传"), color = color, fontSize = 13.sp)
                    Text(rateText(if (download) latest?.down else latest?.up), color = color,
                        fontSize = 17.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
        if (unavailable) Note("系统未提供实时流量数据")
        else Canvas(Modifier.fillMaxWidth().height(88.dp).padding(4.dp)) {
            for (line in 0..3) {
                val y = size.height * line / 3
                drawLine(colors.outlineVariant, Offset(0f, y), Offset(size.width, y), 1.dp.toPx())
            }
            for (download in listOf(true, false)) {
                val color = if (download) colors.primary else colors.secondary
                var prev: Offset? = null
                for (point in points) {
                    val rate = if (download) point.down else point.up
                    val pos = Offset(size.width * (1f - (end - point.time).toFloat() / window),
                        size.height * (1f - rate / peak))
                    prev?.let { drawLine(color, it, pos, 2.dp.toPx()) }
                    prev = pos
                }
                prev?.let { drawCircle(color, 3.dp.toPx(), it) }
            }
        }
        Note("包含 Wi-Fi 和移动数据，仅在概览前台显示时采样。")
    }
}
