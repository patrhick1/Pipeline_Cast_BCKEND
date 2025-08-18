# Placement Management Refactor Plan

## 1. Overview

This document outlines a plan to refactor the placement management system to address the current fragmentation, inconsistencies, and gaps in status tracking. The goal is to create a unified, robust, and auditable system for managing placements from creation to completion.

## 2. Current Process Analysis

The current placement management process is spread across multiple files and workflows, leading to inconsistencies and a lack of proper auditing.

### 2.1. Fragmented Placement Creation

There are at least four different ways that placements are currently created, each with a different initial status:

*   **`nylas_webhooks.py`:** Creates a placement with `current_status` = `"confirmed"` when the `BookingAssistantService` classifies an email as a booking confirmation.
*   **`thread_manager.py`:** Creates a placement with `current_status` = `"in_discussion"` when a reply is received from a non-client email.
*   **`webhooks.py` (Instantly.ai):** Creates a placement with `current_status` = `"initial_reply"` when the first reply is received from an Instantly.ai campaign.
*   **`monitor.py`:** Creates a placement with `current_status` = `"initial_reply"` when the `NylasEmailMonitor` detects a reply.

### 2.2. Inconsistent Status Updates

The `current_status` of a placement can be updated in several ways:

*   **Manual Updates:** Through the API endpoint in `placements.py`.
*   **Automated Updates:**
    *   By the `NylasEmailMonitor` based on simple keyword analysis.
    *   By the Instantly.ai webhook, with a placeholder for status updates.

### 2.3. Major Gap in Status History

The `status_history` table is not being consistently updated. A record is only created in the `nylas_webhooks.py` workflow. **All other placement creation and update processes fail to create a status history record.** This is a critical gap that makes it impossible to audit the lifecycle of a placement.

## 3. Proposed Future Process

To address these issues, we will implement a new, unified placement management process.

### 3.1. Guiding Principles

*   **Single Source of Truth:** The `placements` table should be the single source of truth for the current state of a placement.
*   **Complete Audit Trail:** The `status_history` table should contain a complete and accurate record of all status changes for every placement.
*   **Centralized Logic:** All placement creation and status updates should go through a single, centralized service.
*   **Refactor, Don't Re-create:** We will refactor the existing code to use the new centralized service, avoiding the creation of new files and processes wherever possible.

### 3.2. The New Placement Service

We will create a new service, `PlacementService`, which will be responsible for all placement-related operations. This service will be located in a new file, `podcast_outreach/services/placements.py`.

#### 3.2.1. `PlacementService.create_placement`

This function will be the single entry point for creating new placements. It will:

1.  Take placement data as input.
2.  Create a new record in the `placements` table with a consistent initial status (e.g., `"in_discussion"`).
3.  Create a corresponding record in the `status_history` table to log the creation of the placement.
4.  Return the newly created placement.

#### 3.2.2. `PlacementService.update_placement_status`

This function will be the single entry point for updating the status of a placement. It will:

1.  Take a `placement_id`, a `new_status`, and an optional `changed_by` field as input.
2.  Fetch the current placement from the database to get the `old_status`.
3.  Update the `current_status` and `status_ts` in the `placements` table.
4.  Create a new record in the `status_history` table with the `placement_id`, `old_status`, `new_status`, and `changed_by`.
5.  Return the updated placement.

### 3.3. Refactoring Plan

We will refactor the existing code to use the new `PlacementService`.

#### 3.3.1. `podcast_outreach/api/routers/placements.py`

*   The `update_placement_api` function will be updated to call `PlacementService.update_placement_status` instead of directly calling the database query. This will ensure that all manual status changes are properly logged.

#### 3.3.2. `podcast_outreach/api/routers/nylas_webhooks.py`

*   The `handle_booking_confirmation` function will be updated to call `PlacementService.create_placement` and `PlacementService.update_placement_status`. This will centralize the logic for creating placements from Nylas webhooks.

#### 3.3.3. `podcast_outreach/api/routers/webhooks.py` (Instantly.ai)

*   The `instantly_reply_received_webhook` will be updated to call `PlacementService.create_placement` on the first reply and `PlacementService.update_placement_status` on subsequent replies.

#### 3.3.4. `podcast_outreach/services/email/monitor.py`

*   The `process_reply` method in `NylasEmailMonitor` will be updated to call `PlacementService.create_placement` and `PlacementService.update_placement_status`.

#### 3.3.5. `podcast_outreach/services/email/thread_manager.py`

*   The `_create_placement_from_thread` method will be updated to call `PlacementService.create_placement`.

### 3.4. Database Schema

The existing database schema in `podcast_outreach/database/schema.py` is already well-suited to support this new process. The `placements` and `status_history` tables have all the necessary columns. No changes to the schema are required.

## 4. Implementation Steps

1.  **Create `podcast_outreach/services/placements.py`:**
    *   Implement the `PlacementService` class.
    *   Implement the `create_placement` method.
    *   Implement the `update_placement_status` method.
2.  **Refactor `podcast_outreach/api/routers/placements.py`:**
    *   Update the `update_placement_api` function to use `PlacementService.update_placement_status`.
3.  **Refactor `podcast_outreach/api/routers/nylas_webhooks.py`:**
    *   Update the `handle_booking_confirmation` function to use the `PlacementService`.
4.  **Refactor `podcast_outreach/api/routers/webhooks.py`:**
    *   Update the `instantly_reply_received_webhook` to use the `PlacementService`.
5.  **Refactor `podcast_outreach/services/email/monitor.py`:**
    *   Update the `process_reply` method to use the `PlacementService`.
6.  **Refactor `podcast_outreach/services/email/thread_manager.py`:**
    *   Update the `_create_placement_from_thread` method to use the `PlacementService`.
7.  **Testing:**
    *   Thoroughly test all placement creation and update workflows to ensure that the status is being updated correctly and that the `status_history` table is being populated accurately.

By following this plan, we can create a much more robust and reliable placement management system that will provide a solid foundation for future development.
