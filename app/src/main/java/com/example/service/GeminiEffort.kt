package com.example.service

enum class GeminiEffort {
    MINIMAL, LOW, MEDIUM, HIGH;

    val label: String get() = name.lowercase().replaceFirstChar { it.uppercase() }

    companion object {
        val default = HIGH

        fun fromPreference(value: String?): GeminiEffort =
            entries.firstOrNull { it.name == value } ?: default

        fun supportedBy(model: String): List<GeminiEffort> =
            when (model.trim().removePrefix("models/")) {
                "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3-flash-preview" -> entries
                "gemini-3.8-flash", "gemini-3.1-pro-preview" -> listOf(LOW, MEDIUM, HIGH)
                "gemini-3-pro-preview" -> listOf(LOW, HIGH)
                else -> emptyList()
            }
    }
}
