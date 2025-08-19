# API Documentation: Podcast Discovery Microservice

## Introduction

This document provides instructions for using the AI-Powered Podcast Discovery API. This microservice allows you to find podcasts from a vast database using simple, natural language queries. It intelligently enhances your search terms, queries multiple sources, and returns a clean, structured list of relevant podcasts.

## Endpoint: Search for Podcasts

This is the primary endpoint for the discovery service.

*   **URL:** `https://pgl-backend.onrender.com/v1/discovery/search`
*   **Method:** `POST`
*   **Description:** Submits a natural language query to discover podcasts. The service processes the query, searches internal and external databases, and returns a list of matching podcasts.

---

## Authentication

The endpoint is protected and requires an API key for access. The API key must be included as a request header.

*   **Header Name:** `X-API-KEY`
*   **Value:** Your provided secret API key.

Requests without a valid API key will result in a `401 Unauthorized` error.

---

## Request Body

The request body must be a JSON object containing your search query.

*   **Content-Type:** `application/json`

### Parameters

| Field   | Type   | Description                                       | Required |
| :------ | :----- | :------------------------------------------------ | :------- |
| `query` | string | Your natural language search query for podcasts. | Yes      |

### Example Request Body

```json
{
    "query": "Find me popular podcasts about artificial intelligence and machine learning, sorted by host name"
}
```

---

## Response Body

A successful request will return a `200 OK` status code and a JSON object containing a list of podcast results.

### `PodcastResult` Object Structure

Each object in the `results` array will have the following structure:

| Field            | Type          | Description                                           |
| :--------------- | :------------ | :---------------------------------------------------- |
| `media_id`       | integer       | The unique identifier for the podcast in our system.  |
| `name`           | string        | The name of the podcast.                              |
| `description`    | string, null  | The original description of the podcast.              |
| `ai_description` | string, null  | An AI-generated summary of the podcast.               |
| `image_url`      | string, null  | A URL for the podcast's cover art.                    |
| `website`        | string, null  | The official website of the podcast.                  |
| `host_names`     | array, null   | A list of known hosts for the podcast.                |
| `source_api`     | string, null  | The primary data source (e.g., "ListenNotes").        |

### Example Success Response

```json
{
    "results": [
        {
            "media_id": 123,
            "name": "The AI Podcast",
            "description": "A podcast exploring the latest in artificial intelligence...",
            "ai_description": "This podcast covers topics such as deep learning, neural networks, and the ethics of AI...",
            "image_url": "https://example.com/image.png",
            "website": "https://example.com/ai-podcast",
            "host_names": ["John Doe"],
            "source_api": "ListenNotes"
        },
        {
            "media_id": 456,
            "name": "Machine Learning Street Talk",
            "description": "Covering the latest in ML research and applications...",
            "ai_description": "A technical podcast for ML engineers and researchers, discussing everything from foundational concepts to cutting-edge papers.",
            "image_url": "https://example.com/ml-image.png",
            "website": "https://mlstreettalk.com",
            "host_names": ["Dr. Jane Smith", "Tim Jones"],
            "source_api": "PodscanFM"
        }
    ]
}
```

---

## Error Handling

*   **`401 Unauthorized`**: Your API key is missing or invalid.
*   **`422 Unprocessable Entity`**: The request body is malformed or missing the required `query` field.
*   **`500 Internal Server Error`**: An unexpected error occurred on the server.

---

## Full `curl` Example

Here is a complete example of how to call the endpoint from the command line.

```bash
curl -X POST "https://pgl-backend.onrender.com/v1/discovery/search" \
-H "Content-Type: application/json" \
-H "X-API-KEY: YOUR_SECRET_API_KEY_HERE" \
-d '{
    "query": "I want to find podcasts about startups and venture capital"
}'
```
