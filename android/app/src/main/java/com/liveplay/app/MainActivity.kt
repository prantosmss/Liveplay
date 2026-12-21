package com.liveplay.app

import android.os.Bundle
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.DividerItemDecoration
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import com.google.android.material.button.MaterialButton
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : AppCompatActivity() {

    private companion object {
        const val PREFS_NAME = "liveplay_prefs"
        const val KEY_SERVER_URL = "server_url"
        const val DEFAULT_SERVER_URL = "http://192.168.137.1:8765"
    }

    private lateinit var etServerUrl: EditText
    private lateinit var tvStatus: TextView
    private lateinit var tvEmpty: TextView
    private lateinit var swipeRefresh: SwipeRefreshLayout
    private lateinit var adapter: EntriesAdapter

    private var roots: List<RootItem> = emptyList()
    private var currentRootName: String? = null
    private var currentPath: String = ""
    private var currentEntries: List<EntryItem> = emptyList()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        etServerUrl = findViewById(R.id.etServerUrl)
        tvStatus = findViewById(R.id.tvStatus)
        tvEmpty = findViewById(R.id.tvEmpty)
        swipeRefresh = findViewById(R.id.swipeRefresh)

        val btnConnect: MaterialButton = findViewById(R.id.btnConnect)
        val btnUp: MaterialButton = findViewById(R.id.btnUp)
        val btnRefresh: MaterialButton = findViewById(R.id.btnRefresh)
        val btnRoots: MaterialButton = findViewById(R.id.btnRoots)
        val rvEntries: RecyclerView = findViewById(R.id.rvEntries)

        adapter = EntriesAdapter { entry ->
            onEntryClicked(entry)
        }
        rvEntries.layoutManager = LinearLayoutManager(this)
        rvEntries.adapter = adapter
        rvEntries.addItemDecoration(DividerItemDecoration(this, DividerItemDecoration.VERTICAL))

        etServerUrl.setText(loadServerUrl())
        etServerUrl.setOnEditorActionListener { _, actionId, _ ->
            if (actionId == EditorInfo.IME_ACTION_DONE) {
                connectAndLoadRoots()
                true
            } else {
                false
            }
        }

        btnConnect.setOnClickListener { connectAndLoadRoots() }
        btnUp.setOnClickListener { navigateUp() }
        btnRefresh.setOnClickListener { refreshCurrent() }
        btnRoots.setOnClickListener { showRootPicker() }

        swipeRefresh.setOnRefreshListener { refreshCurrent() }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (!navigateUp()) {
                    isEnabled = false
                    onBackPressedDispatcher.onBackPressed()
                }
            }
        })

        updateStatus(getString(R.string.status_idle))
        updateEmptyState()
    }

    private fun connectAndLoadRoots() {
        val url = normalizedServerUrl()
        if (url == null) {
            showError("Please enter a valid server URL (example: http://192.168.137.1:8765)")
            return
        }
        saveServerUrl(url)
        etServerUrl.setText(url)
        loadRoots()
    }

    private fun loadRoots() {
        val baseUrl = normalizedServerUrl() ?: run {
            showError("Invalid server URL.")
            return
        }

        lifecycleScope.launch {
            setLoading(true)
            updateStatus("Connecting to $baseUrl …")
            try {
                val fetchedRoots = withContext(Dispatchers.IO) {
                    val url = ApiClient.buildUrl(baseUrl, "/api/roots", emptyMap())
                    val body = ApiClient.getText(url)
                    parseRoots(body)
                }
                roots = fetchedRoots
                if (roots.isEmpty()) {
                    currentRootName = null
                    currentPath = ""
                    currentEntries = emptyList()
                    adapter.submitList(emptyList())
                    updateStatus("No roots available from server.")
                    updateEmptyState("No roots found. Check server configuration.")
                    return@launch
                }

                val existing = roots.firstOrNull { it.name == currentRootName && it.exists }
                when {
                    existing != null -> {
                        openRoot(existing.name)
                    }
                    roots.size == 1 -> {
                        openRoot(roots.first().name)
                    }
                    else -> {
                        currentRootName = null
                        currentPath = ""
                        currentEntries = emptyList()
                        adapter.submitList(emptyList())
                        updateStatus("Select a root to browse.")
                        updateEmptyState()
                        showRootPicker()
                    }
                }
            } catch (e: Exception) {
                showError("Failed to load roots: ${e.message ?: "unknown error"}")
                updateStatus("Connection failed.")
            } finally {
                setLoading(false)
            }
        }
    }

    private fun openRoot(rootName: String) {
        val root = roots.firstOrNull { it.name == rootName }
        if (root == null) {
            showError("Root not found: $rootName")
            return
        }
        if (!root.exists) {
            showError("Root is not available: $rootName")
            return
        }
        currentRootName = rootName
        currentPath = ""
        loadList()
    }

    private fun loadList() {
        val baseUrl = normalizedServerUrl() ?: run {
            showError("Invalid server URL.")
            return
        }
        val rootName = currentRootName
        if (rootName.isNullOrBlank()) {
            updateStatus(getString(R.string.status_no_root))
            currentEntries = emptyList()
            adapter.submitList(emptyList())
            updateEmptyState()
            return
        }

        lifecycleScope.launch {
            setLoading(true)
            updateStatus("Loading ${formatLocation(rootName, currentPath)} …")
            try {
                val response = withContext(Dispatchers.IO) {
                    val params = linkedMapOf(
                        "root" to rootName,
                        "path" to currentPath
                    )
                    val url = ApiClient.buildUrl(baseUrl, "/api/list", params)
                    val body = ApiClient.getText(url)
                    parseListResponse(body)
                }

                // Keep local navigation state in sync with server response.
                currentRootName = response.root.ifBlank { rootName }
                currentPath = response.path
                currentEntries = response.entries
                adapter.submitList(currentEntries)
                updateStatus(formatLocation(response.root.ifBlank { rootName }, response.path))
                updateEmptyState()
            } catch (e: Exception) {
                showError("Failed to load folder: ${e.message ?: "unknown error"}")
                updateStatus("Error loading ${formatLocation(rootName, currentPath)}")
                currentEntries = emptyList()
                adapter.submitList(emptyList())
                updateEmptyState("Could not load this folder.")
            } finally {
                setLoading(false)
            }
        }
    }

    private fun onEntryClicked(entry: EntryItem) {
        val rootName = currentRootName
        if (rootName.isNullOrBlank()) {
            Toast.makeText(this, "Select a root first.", Toast.LENGTH_SHORT).show()
            return
        }

        if (entry.type == "dir") {
            currentPath = if (currentPath.isEmpty()) entry.name else currentPath + "/" + entry.name
            loadList()
            return
        }

        val baseUrl = normalizedServerUrl()
        if (baseUrl == null) {
            showError("Invalid server URL.")
            return
        }

        val relPath = if (currentPath.isEmpty()) entry.name else currentPath + "/" + entry.name
        val streamUrl = ApiClient.buildUrl(
            baseUrl,
            "/api/stream",
            linkedMapOf(
                "root" to rootName,
                "path" to relPath
            )
        )
        PlayerLauncher.openInExternalPlayer(this, streamUrl, entry.name)
    }

    private fun navigateUp(): Boolean {
        if (currentRootName == null) {
            Toast.makeText(this, "No root selected.", Toast.LENGTH_SHORT).show()
            return false
        }
        if (currentPath.isEmpty()) {
            // At root top level: clear root selection and prompt.
            currentRootName = null
            currentEntries = emptyList()
            adapter.submitList(emptyList())
            updateStatus("Select a root to browse.")
            updateEmptyState()
            if (roots.size > 1) {
                showRootPicker()
            }
            return true
        }

        currentPath = currentPath.substringBeforeLast('/', "")
        loadList()
        return true
    }

    private fun refreshCurrent() {
        when {
            currentRootName != null -> loadList()
            else -> loadRoots()
        }
    }

    private fun showRootPicker() {
        if (roots.isEmpty()) {
            Toast.makeText(this, "No roots loaded. Tap Connect first.", Toast.LENGTH_SHORT).show()
            return
        }
        val labels = roots.map { root ->
            if (root.exists) root.name else "${root.name} (unavailable)"
        }.toTypedArray()

        AlertDialog.Builder(this)
            .setTitle(R.string.pick_root)
            .setItems(labels) { _, which ->
                val selected = roots[which]
                if (!selected.exists) {
                    Toast.makeText(this, "Root is unavailable: ${selected.name}", Toast.LENGTH_SHORT).show()
                } else {
                    openRoot(selected.name)
                }
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun normalizedServerUrl(): String? {
        val raw = etServerUrl.text?.toString()?.trim().orEmpty()
        if (raw.isEmpty()) return null
        val noTrailingSlash = raw.trimEnd('/')
        val withScheme = when {
            noTrailingSlash.startsWith("http://", ignoreCase = true) -> noTrailingSlash
            noTrailingSlash.startsWith("https://", ignoreCase = true) -> noTrailingSlash
            else -> "http://$noTrailingSlash"
        }
        return withScheme.trimEnd('/')
    }

    private fun saveServerUrl(url: String) {
        getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
            .edit()
            .putString(KEY_SERVER_URL, url)
            .apply()
    }

    private fun loadServerUrl(): String {
        return getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
            .getString(KEY_SERVER_URL, DEFAULT_SERVER_URL)
            ?: DEFAULT_SERVER_URL
    }

    private fun setLoading(loading: Boolean) {
        swipeRefresh.isRefreshing = loading
    }

    private fun updateStatus(message: String) {
        tvStatus.text = message
    }

    private fun updateEmptyState(message: String? = null) {
        val isEmpty = currentEntries.isEmpty()
        tvEmpty.text = message ?: if (currentRootName == null) getString(R.string.status_no_root) else getString(R.string.empty_folder)
        tvEmpty.visibility = if (isEmpty) TextView.VISIBLE else TextView.GONE
    }

    private fun showError(message: String) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show()
    }

    private fun formatLocation(root: String, path: String): String {
        return if (path.isBlank()) "$root:/" else "$root:/$path"
    }
}
