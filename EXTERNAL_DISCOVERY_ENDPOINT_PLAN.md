# Revised Plan: AI-Powered Podcast Discovery Endpoint

**Objective:** To build a secure, high-performance API endpoint that allows external tools to discover podcasts using natural language. The service will intelligently process queries, search the local database and external APIs (ListenNotes, Podscan), and persist new findings, creating a continuously improving data asset.

---

### **Section 1: Guiding Principles (DRY & Reusability)**

This project will adhere strictly to the DRY (Don't Repeat Yourself) principle by integrating with and reusing existing services. This ensures consistency, reduces maintenance, and leverages tested code.

**Key Reusable Components:**
*   **AI Service:** `services.ai.gemini_client.GeminiService` for all natural language processing.
*   **Podcast Fetching:** `services.media.podcast_fetcher.MediaFetcher`, which already contains the logic for searching ListenNotes and Podscan, will be used for all external API calls.
*   **Database Queries:** Functions within `database.queries.media` will be used for searching the local `media` table and for "upserting" new podcast records.
*   **API Security:** The existing API key authentication from `api.dependencies` will be used to secure the endpoint.

---

### **Section 2: Phase 1: Core Service Implementation**

A new, self-contained service will be created to orchestrate the discovery process.

*   **Step 2.1: Create the `ExternalDiscoveryService`**
    *   **Action:** Create a new file: `podcast_outreach/services/discovery/external_discovery_service.py`.
    *   **Class:** `ExternalDiscoveryService` will be the main class. It will be initialized with the `MediaFetcher` and `GeminiService`.

*   **Step 2.2: Implement Smart Query Analysis**
    *   **Action:** Create a private method `_analyze_query(natural_query: str)` within the service.
    *   **Implementation:**
        1.  Utilize the `GeminiService`.
        2.  Construct a detailed prompt instructing the model to act as a "search query expert".
        3.  The prompt will ask the AI to extract two key pieces of information from the user's query:
            *   `enhanced_keywords`: A list of 3-5 semantically related keywords (e.g., "startup podcasts" -> `["business", "startup", "entrepreneurship", "venture capital"]`).
            *   `sorting_preference`: A standardized string representing the desired sort order (e.g., `alphabetical`, `by_host`, `by_source`, `mixed`). Default to `mixed`.
        4.  The method will return a structured dictionary containing these extracted parameters.

*   **Step 2.3: Implement Unified Search Strategy**
    *   **Action:** Create a public method `search(query: str)`. This will be the main entry point for the service.
    *   **Implementation:**
        1.  Call `_analyze_query()` to get the enhanced keywords and sorting preference.
        2.  **Local Database Search:** Use a function (e.g., `search_media_by_keywords`) from `database/queries/media.py` to perform a full-text search on the `media` table using the `enhanced_keywords`. If such a search function doesn't exist, it will be created as part of this plan.
        3.  **External API Search:** In parallel, call the existing `MediaFetcher` service. The `MediaFetcher` will be responsible for querying both ListenNotes and Podscan using the `enhanced_keywords` and saving any new podcasts it finds directly to the `media` table. This reuses the entire existing external discovery and persistence pipeline.
        4.  **Combine Results:** After the `MediaFetcher` has completed, run the local database search *again* to include the newly saved podcasts in the final result set.

*   **Step 2.4: Implement Deduplication, Sorting, and Selection**
    *   **Action:** Create a private method `_process_results(podcasts: list, sorting_preference: str)`.
    *   **Implementation:**
        1.  **Deduplicate:** Although `MediaFetcher` handles some deduplication, an additional layer here will ensure no duplicates from the combined search. A simple dictionary-based deduplication on `media_id` will be effective.
        2.  **Sort:** Apply the sorting logic based on the `sorting_preference` extracted from the query.
        3.  **Select:** Return the top 10 unique, sorted results to guarantee a consistent and high-quality response, as specified in the ideal requirements.

---

### **Section 3: Phase 2: API Endpoint Exposure**

This phase makes the service available to external tools via a secure, versioned API.

*   **Step 3.1: Create a New Discovery API Router**
    *   **Action:** Create a new router file: `podcast_outreach/api/routers/discovery.py`.
    *   **Purpose:** To provide a dedicated home for all current and future discovery-related endpoints.

*   **Step 3.2: Define the Endpoint and Schemas**
    *   **Action:** Define the `POST` endpoint and its data contracts within the new router.
    *   **Endpoint:** `POST /v1/discovery/search`
    *   **Request Schema:** Create a Pydantic model `DiscoveryRequest(query: str)`.
    *   **Response Schema:** Create a Pydantic model `PodcastResult` with key fields from the `media` table (e.g., `name`, `description`, `host_names`, `website`, `image_url`, `source_api`). The endpoint will return a `DiscoveryResponse` model containing `results: list[PodcastResult]`. This provides a rich, structured response for consuming applications.
    *   **Security:** The endpoint will be protected by the existing API key dependency from `api/dependencies.py`.

---

### **Summary of New and Modified Files**

*   **New Files:**
    *   `podcast_outreach/services/discovery/external_discovery_service.py`: Contains the new orchestration logic.
    *   `podcast_outreach/api/routers/discovery.py`: Defines the new public-facing API endpoint.
*   **Modified Files:**
    *   `podcast_outreach/main.py`: To include the new `discovery` router in the FastAPI application.
    *   `podcast_outreach/database/queries/media.py`: Potentially add a new `search_media_by_keywords` function if a suitable one doesn't already exist.