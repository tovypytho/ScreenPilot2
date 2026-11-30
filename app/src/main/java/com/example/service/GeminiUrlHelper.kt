package com.example.service

import java.net.URI

object GeminiUrlHelper {
    const val DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
    const val DEFAULT_MODEL = "gemini-3.5-flash-lite"

    fun currentModel(model: String): String =
        if (model.trim().removePrefix("models/") == "gemini-3.1-flash-lite") DEFAULT_MODEL else model

    
    fun normalizeBaseUrl(baseUrl: String): String {
        val trimmed = baseUrl.trim()
        if (trimmed.isEmpty()) {
            throw IllegalArgumentException("Invalid Gemini base URL.")
        }
        if (!trimmed.startsWith("https://")) {
            throw IllegalArgumentException("Invalid Gemini base URL.")
        }
        var normalized = trimmed
        while (normalized.endsWith("/")) {
            normalized = normalized.dropLast(1)
        }
        val uri = runCatching { URI(normalized) }.getOrNull()
        if (uri?.host.isNullOrEmpty() || uri?.userInfo != null ||
            uri?.rawQuery != null || uri?.rawFragment != null
        ) {
            throw IllegalArgumentException("Invalid Gemini base URL.")
        }
        if (normalized.contains("/models/")) {
            throw IllegalArgumentException("Invalid Gemini base URL.")
        }
        if (normalized.endsWith(":generateContent")) {
            throw IllegalArgumentException("Invalid Gemini base URL.")
        }
        // never append /v1beta twice, if /v1beta/v1beta is detected, reject
        if (normalized.contains("/v1beta/v1beta")) {
            throw IllegalArgumentException("Invalid Gemini base URL.")
        }
        return normalized
    }

    fun normalizeModel(model: String): String {
        val trimmed = model.trim()
        if (trimmed.isEmpty()) {
            throw IllegalArgumentException("Invalid Gemini model setting.")
        }
        val cleanModel = if (trimmed.startsWith("models/")) {
            trimmed.substring(7)
        } else {
            trimmed
        }
        if (!cleanModel.matches(Regex("[A-Za-z0-9][A-Za-z0-9._-]*")) || cleanModel.contains("..")) {
            throw IllegalArgumentException("Invalid Gemini model setting.")
        }
        return cleanModel
    }

    fun buildEndpoint(baseUrl: String, model: String): String {
        val normBase = normalizeBaseUrl(baseUrl)
        val normModel = normalizeModel(model)
        // Never URL encode the colon because it's part of the method suffix (:generateContent), not part of the model value
        return "$normBase/models/$normModel:generateContent"
    }
}
