package com.liveplay.app

import org.json.JSONArray
import org.json.JSONObject

data class RootItem(
    val name: String,
    val path: String,
    val exists: Boolean
)

data class EntryItem(
    val name: String,
    val type: String,
    val size: Long?,
    val mtime: Long,
    val ext: String
)

data class ListResponse(
    val root: String,
    val path: String,
    val entries: List<EntryItem>
)

fun parseRoots(json: String): List<RootItem> {
    val array = JSONArray(json)
    val result = ArrayList<RootItem>(array.length())
    for (i in 0 until array.length()) {
        val obj = array.optJSONObject(i) ?: continue
        val name = obj.optString("name", "").trim()
        if (name.isEmpty()) continue
        result.add(
            RootItem(
                name = name,
                path = obj.optString("path", ""),
                exists = obj.optBoolean("exists", false)
            )
        )
    }
    return result
}

fun parseListResponse(json: String): ListResponse {
    val obj = JSONObject(json)
    val root = obj.optString("root", "")
    val path = obj.optString("path", "")
    val entriesArray = obj.optJSONArray("entries") ?: JSONArray()
    val entries = ArrayList<EntryItem>(entriesArray.length())
    for (i in 0 until entriesArray.length()) {
        val item = entriesArray.optJSONObject(i) ?: continue
        val name = item.optString("name", "").trim()
        if (name.isEmpty()) continue
        val type = item.optString("type", "file")
        val size = if (item.isNull("size")) null else item.optLong("size", -1L).let { if (it < 0) null else it }
        val mtime = item.optLong("mtime", 0L)
        val ext = item.optString("ext", "").lowercase()
        entries.add(
            EntryItem(
                name = name,
                type = type,
                size = size,
                mtime = mtime,
                ext = ext
            )
        )
    }
    return ListResponse(root = root, path = path, entries = entries)
}
