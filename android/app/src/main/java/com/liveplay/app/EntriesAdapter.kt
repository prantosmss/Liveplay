package com.liveplay.app

import android.text.format.Formatter
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import java.text.DateFormat
import java.util.Date
import java.util.Locale

class EntriesAdapter(
    private val onItemClick: (EntryItem) -> Unit
) : RecyclerView.Adapter<EntriesAdapter.EntryViewHolder>() {

    private val items = mutableListOf<EntryItem>()
    private val dateFormat: DateFormat = DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT)

    fun submitList(newItems: List<EntryItem>) {
        items.clear()
        items.addAll(newItems)
        notifyDataSetChanged()
    }

    fun clear() {
        items.clear()
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): EntryViewHolder {
        val view = LayoutInflater.from(parent.context).inflate(R.layout.item_entry, parent, false)
        return EntryViewHolder(view, onItemClick)
    }

    override fun onBindViewHolder(holder: EntryViewHolder, position: Int) {
        holder.bind(items[position], dateFormat)
    }

    override fun getItemCount(): Int = items.size

    class EntryViewHolder(
        itemView: View,
        private val onItemClick: (EntryItem) -> Unit
    ) : RecyclerView.ViewHolder(itemView) {
        private val iconView: TextView = itemView.findViewById(R.id.tvIcon)
        private val nameView: TextView = itemView.findViewById(R.id.tvName)
        private val metaView: TextView = itemView.findViewById(R.id.tvMeta)
        private var currentItem: EntryItem? = null

        init {
            itemView.setOnClickListener {
                currentItem?.let(onItemClick)
            }
        }

        fun bind(item: EntryItem, dateFormat: DateFormat) {
            currentItem = item
            nameView.text = item.name
            iconView.text = iconFor(item)
            metaView.text = metaFor(item, dateFormat)
        }

        private fun iconFor(item: EntryItem): String {
            if (item.type == "dir") return "📁"
            return when (item.ext.lowercase(Locale.ROOT)) {
                "mp4", "mkv", "avi", "mov", "webm", "m4v", "ts", "m2ts", "wmv", "flv", "3gp" -> "🎬"
                "mp3", "flac", "m4a", "aac", "wav", "ogg", "opus" -> "🎵"
                "jpg", "jpeg", "png", "gif", "webp", "bmp", "heic", "heif" -> "🖼️"
                "pdf" -> "📕"
                "txt", "md", "log", "json", "xml", "csv", "srt", "sub", "ass" -> "📝"
                "zip", "rar", "7z", "tar", "gz", "bz2" -> "📦"
                "apk" -> "📦"
                else -> "📄"
            }
        }

        private fun metaFor(item: EntryItem, dateFormat: DateFormat): String {
            if (item.type == "dir") return "Folder"
            val sizeText = formatSize(item.size)
            val dateText = formatDate(item.mtime, dateFormat)
            return when {
                sizeText.isNotEmpty() && dateText.isNotEmpty() -> "$sizeText • $dateText"
                sizeText.isNotEmpty() -> sizeText
                dateText.isNotEmpty() -> dateText
                else -> "File"
            }
        }

        private fun formatSize(size: Long?): String {
            if (size == null || size < 0) return ""
            return Formatter.formatShortFileSize(itemView.context, size)
        }

        private fun formatDate(mtimeSeconds: Long, dateFormat: DateFormat): String {
            if (mtimeSeconds <= 0L) return ""
            return try {
                dateFormat.format(Date(mtimeSeconds * 1000L))
            } catch (_: Exception) {
                ""
            }
        }
    }
}
