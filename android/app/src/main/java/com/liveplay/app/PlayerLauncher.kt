package com.liveplay.app

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.webkit.MimeTypeMap
import android.widget.Toast
import java.util.Locale

object PlayerLauncher {

    private val VIDEO_EXTENSIONS = setOf(
        "mp4", "mkv", "avi", "mov", "webm", "m4v", "ts", "m2ts", "wmv", "flv", "3gp"
    )

    private val AUDIO_EXTENSIONS = setOf(
        "mp3", "flac", "m4a", "aac", "wav", "ogg"
    )

    fun openInExternalPlayer(activity: Activity, streamUrl: String, fileName: String) {
        val mime = resolveMimeType(fileName)
        val intent = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(Uri.parse(streamUrl), mime)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            putExtra(Intent.EXTRA_TITLE, fileName)
        }

        try {
            activity.startActivity(Intent.createChooser(intent, "Play with"))
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(activity, activity.getString(R.string.no_player_found), Toast.LENGTH_LONG).show()
        } catch (e: Exception) {
            Toast.makeText(activity, "Could not open player: ${e.message ?: "unknown error"}", Toast.LENGTH_LONG).show()
        }
    }

    private fun resolveMimeType(fileName: String): String {
        val ext = fileName.substringAfterLast('.', "").lowercase(Locale.ROOT)
        if (ext.isNotEmpty()) {
            val mapped = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext)
            if (!mapped.isNullOrBlank()) {
                return mapped
            }
        }
        return when (ext) {
            in VIDEO_EXTENSIONS -> "video/*"
            in AUDIO_EXTENSIONS -> "audio/*"
            else -> "*/*"
        }
    }
}
