package com.lvsugars.campuslink

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val day = lightColorScheme(
    primary = Color(0xFF125CDC),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFE5F0FF),
    onPrimaryContainer = Color(0xFF1051BC),
    secondary = Color(0xFF087D64),
    secondaryContainer = Color(0xFFE0F7EE),
    tertiary = Color(0xFFAB6105),
    background = Color(0xFFF2F7FC),
    surface = Color.White,
    onSurface = Color(0xFF102441),
    onBackground = Color(0xFF102441),
    onSurfaceVariant = Color(0xFF4B637E),
    outlineVariant = Color(0xFFDBE7F2)
)

private val night = darkColorScheme(
    primary = Color(0xFF63CAFF),
    onPrimary = Color(0xFF082346),
    primaryContainer = Color(0xFF123456),
    onPrimaryContainer = Color(0xFFE3F7FF),
    secondary = Color(0xFF56DEB7),
    secondaryContainer = Color(0xFF123B39),
    tertiary = Color(0xFFFFBF77),
    background = Color(0xFF070F1E),
    surface = Color(0xFF0E1C30),
    onSurface = Color(0xFFEAF5FF),
    onBackground = Color(0xFFEAF5FF),
    onSurfaceVariant = Color(0xFFB1C9E0),
    outlineVariant = Color(0xFF203750)
)

@Composable
fun CampusLinkTheme(themeMode: ThemeMode, content: @Composable (Boolean) -> Unit) {
    val dark = when (themeMode) {
        ThemeMode.SYSTEM -> isSystemInDarkTheme()
        ThemeMode.DARK -> true
        ThemeMode.LIGHT -> false
    }
    MaterialTheme(colorScheme = if (dark) night else day) { content(dark) }
}
