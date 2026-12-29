package com.lvsugars.campuslink

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color

@Immutable
data class TelemetryPalette(
    val isDark: Boolean,
    val canvas: Color,
    val surface: Color,
    val surfaceInset: Color,
    val border: Color,
    val ink1: Color,
    val ink2: Color,
    val ink3: Color,
    val cyan: Color,
    val emerald: Color,
    val violet: Color,
    val amber: Color,
    val crimson: Color,
    val primaryBtnBg: Color,
    val primaryBtnInk: Color
)

val DarkTelemetryPalette = TelemetryPalette(
    isDark = true,
    canvas = Color(0xFF05070C),
    surface = Color(0xFF0C111B),
    surfaceInset = Color(0xFF070A11),
    border = Color(0x2694A3B8),
    ink1 = Color(0xFFEDF2F8),
    ink2 = Color(0xFF94A3B8),
    ink3 = Color(0xFF5B6B82),
    cyan = Color(0xFF38BDF8),
    emerald = Color(0xFF10F2A3),
    violet = Color(0xFF818CF8),
    amber = Color(0xFFFBBF24),
    crimson = Color(0xFFFB7185),
    primaryBtnBg = Color(0xFF0EA5E9),
    primaryBtnInk = Color(0xFFFFFFFF)
)

val LightTelemetryPalette = TelemetryPalette(
    isDark = false,
    canvas = Color(0xFFEEF2F7),
    surface = Color(0xFFFFFFFF),
    surfaceInset = Color(0xFFE5ECF4),
    border = Color(0x1F0F172A),
    ink1 = Color(0xFF0B1220),
    ink2 = Color(0xFF475569),
    ink3 = Color(0xFF7B8BA1),
    cyan = Color(0xFF0284C7),
    emerald = Color(0xFF059669),
    violet = Color(0xFF4F46E5),
    amber = Color(0xFFD97706),
    crimson = Color(0xFFE11D48),
    primaryBtnBg = Color(0xFF0F172A),
    primaryBtnInk = Color(0xFFFFFFFF)
)

val LocalTelemetryPalette = staticCompositionLocalOf { DarkTelemetryPalette }

@Composable
fun CampusLinkTheme(
    themeMode: ThemeMode,
    content: @Composable () -> Unit
) {
    val useDark = when (themeMode) {
        ThemeMode.DARK -> true
        ThemeMode.LIGHT -> false
        ThemeMode.SYSTEM -> isSystemInDarkTheme()
    }
    val palette = if (useDark) DarkTelemetryPalette else LightTelemetryPalette
    val colorScheme = if (useDark) {
        darkColorScheme(
            primary = palette.cyan,
            secondary = palette.emerald,
            tertiary = palette.violet,
            background = palette.canvas,
            surface = palette.surface,
            onPrimary = Color.White,
            onBackground = palette.ink1,
            onSurface = palette.ink1,
            error = palette.crimson
        )
    } else {
        lightColorScheme(
            primary = palette.cyan,
            secondary = palette.emerald,
            tertiary = palette.violet,
            background = palette.canvas,
            surface = palette.surface,
            onPrimary = Color.White,
            onBackground = palette.ink1,
            onSurface = palette.ink1,
            error = palette.crimson
        )
    }
    CompositionLocalProvider(LocalTelemetryPalette provides palette) {
        MaterialTheme(colorScheme = colorScheme, content = content)
    }
}
