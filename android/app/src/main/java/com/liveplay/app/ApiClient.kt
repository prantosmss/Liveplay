package com.liveplay.app

import java.io.BufferedReader
import java.io.IOException
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

object ApiClient {

    fun getText(urlString: String, timeoutMs: Int = 10000): String {
        val url = URL(urlString)
        val connection = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = timeoutMs
            readTimeout = timeoutMs
            setRequestProperty("Accept", "application/json")
            instanceFollowRedirects = true
        }

        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) {
                connection.inputStream
            } else {
                connection.errorStream
            }

            val body = if (stream != null) {
                BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { reader ->
                    val sb = StringBuilder()
                    var line: String?
                    while (reader.readLine().also { line = it } != null) {
                        sb.append(line)
                    }
                    sb.toString()
                }
            } else {
                ""
            }

            if (code !in 200..299) {
                val detail = body.take(300).ifBlank { connection.responseMessage ?: "HTTP error" }
                throw IOException("HTTP $code: $detail")
            }

            return body
        } finally {
            connection.disconnect()
        }
    }

    fun buildUrl(base: String, pathAndQueryBase: String, params: Map<String, String>): String {
        val normalizedBase = base.trim().trimEnd('/')
        val normalizedPath = if (pathAndQueryBase.startsWith("/")) pathAndQueryBase else "/$pathAndQueryBase"
        if (params.isEmpty()) {
            return normalizedBase + normalizedPath
        }
        val query = params.entries.joinToString("&") { (key, value) ->
            URLEncoder.encode(key, "UTF-8") + "=" + URLEncoder.encode(value, "UTF-8")
        }
        return "$normalizedBase$normalizedPath?$query"
    }
}
