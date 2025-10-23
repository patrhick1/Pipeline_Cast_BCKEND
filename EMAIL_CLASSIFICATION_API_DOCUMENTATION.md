# Email Thread Classification API Documentation

**For Frontend Developers**

This document provides comprehensive API specifications for email thread classification features in both client and admin inboxes.

---

## Table of Contents

- [Overview](#overview)
- [AI Classification Types](#ai-classification-types)
- [Client Inbox Endpoints](#client-inbox-endpoints)
- [Admin Inbox Endpoints](#admin-inbox-endpoints)
- [Authentication](#authentication)
- [Error Handling](#error-handling)
- [Code Examples](#code-examples)

---

## Overview

The email classification system uses AI to automatically categorize email responses from podcast hosts. The system supports:

- **Automatic AI classification** when emails arrive via webhook
- **Manual classification filtering** to find specific response types
- **Custom classification values** - users can set ANY classification string (not limited to AI categories)
- **Manual override** for admin users to correct AI classifications

### Key Points

1. **AI Classifications**: The system auto-classifies emails into 8 categories (see below)
2. **Custom Classifications**: You can filter by or set ANY string value, not just the 8 AI categories
3. **Backend Filtering**: Classification filtering happens in the database for optimal performance
4. **Case Sensitive**: Classification values are case-sensitive strings

---

## AI Classification Types

The booking assistant AI automatically classifies incoming emails into these 8 categories:

| Classification | Description | Example Email Content |
|---------------|-------------|----------------------|
| **Accepted** | Confirmed booking - host agrees to have the guest | "We'd love to have you on the show!" |
| **Conditional** | Host has questions or requirements before confirming | "We'd like to have you, but please answer these questions first..." |
| **No Guests** | Complete dead-end - podcast doesn't accept guests at all | "We do not allow guests on our podcast" |
| **Identity-based rejection** | Rejected based on demographics/identity mismatch | "We only accept women entrepreneurs" |
| **Topic-based rejection** | Rejected based on subject matter mismatch | "We only feature tech founders" |
| **Qualification-based rejection** | Soft rejection that could be challenged with more info | "We only accept CEOs with 10,000+ Twitter followers" |
| **Pay-to-Play** | Only accepts paid placements | "We only offer paid guest spots at $500/episode" |
| **Others** | Any response that doesn't fit the above categories | Miscellaneous responses, unclear replies, etc. |

### Classification Assignment

- **Automatic**: AI classifies emails when webhook receives inbound message
- **Manual Override**: Admins can change classification via PATCH endpoint
- **Custom Values**: Users can set ANY custom classification string (not restricted to the 8 AI categories above)
- **NULL Handling**: Threads without AI classification will have `classification: null` in API responses
  - Old threads created before classification feature: `null`
  - Threads that haven't received new replies since feature launch: `null`
  - Frontend should display "Unclassified" or similar for null values
  - Users can manually classify via admin PATCH endpoint

### Automatic Media Flagging (Pay-to-Play)

**Important**: When an email thread is classified as "Pay-to-Play" (either automatically by AI or manually by admin), the system automatically flags the associated podcast/media in the database:

- **What happens**: The `media.is_paid_to_play` field is set to `TRUE`
- **When it happens**:
  - Automatically when AI classifies an inbound email as "Pay-to-Play"
  - Automatically when admin manually sets classification to "Pay-to-Play"
- **Purpose**: Tracks which podcasts require payment for guest appearances
- **Persistence**: Once flagged, the media remains marked as paid-to-play (not automatically unflagged)
- **Use case**: Helps filter out paid podcasts in future discovery/matching workflows

**Example workflow**:
```
1. Podcast host replies: "We charge $500 per guest appearance"
2. AI classifies email as "Pay-to-Play"
3. email_threads.classification = "Pay-to-Play"
4. media.is_paid_to_play = TRUE (automatically)
5. Future matches skip this podcast for clients not interested in paid placements
```

---

## Client Inbox Endpoints

### GET `/inbox/threads`

Retrieve email threads for the authenticated client user with optional classification filtering.

#### Authentication
**Required**: Client session cookie (`pgl_session_id`)

#### Request Parameters

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `folder` | string | No | `"inbox"` | Email folder (`inbox`, `sent`, `archive`, `starred`, `all`) |
| `unread_only` | boolean | No | `false` | Show only unread threads |
| `starred_only` | boolean | No | `false` | Show only starred threads |
| `search_query` | string | No | `null` | Search threads by subject |
| `pitch_id` | integer | No | `null` | Filter by specific pitch ID |
| `classification` | string | No | `null` | Filter by classification (case-sensitive) |
| `page` | integer | No | `1` | Page number (min: 1) |
| `size` | integer | No | `20` | Page size (min: 1, max: 100) |

#### Response Format

```json
{
  "threads": [
    {
      "thread_id": "abc123xyz",
      "subject": "Re: Guest opportunity for The Tech Podcast",
      "snippet": "Thanks for reaching out! We'd love to have...",
      "from_email": "host@podcast.com",
      "from_name": "Jane Doe",
      "date": "2025-10-20T15:30:00Z",
      "unread": false,
      "starred": true,
      "folder": "inbox",
      "has_attachments": false,
      "message_count": 3,
      "classification": "Conditional",
      "pitch_id": 456,
      "campaign_id": "uuid-string",
      "placement_id": null,
      "media_id": 789,
      "media_name": "The Tech Podcast"
    }
  ],
  "total": 42,
  "page": 1,
  "size": 20,
  "pages": 3
}
```

#### Response Fields

| Field | Type | Description |
|-------|------|-------------|
| `thread_id` | string | Nylas thread ID (unique identifier) |
| `subject` | string | Email subject line |
| `snippet` | string | Preview of latest message content |
| `from_email` | string | Sender's email address |
| `from_name` | string | Sender's display name |
| `date` | string (ISO 8601) | Timestamp of last message |
| `unread` | boolean | Whether thread has unread messages |
| `starred` | boolean | Whether thread is starred |
| `folder` | string | Current folder location |
| `has_attachments` | boolean | Whether thread has attachments |
| `message_count` | integer | Number of messages in thread |
| `classification` | string \| null | AI or manually-set classification |
| `pitch_id` | integer \| null | Associated pitch ID |
| `campaign_id` | string \| null | Associated campaign UUID |
| `placement_id` | integer \| null | Associated placement ID (if booked) |
| `media_id` | integer \| null | Associated podcast/media ID |
| `media_name` | string \| null | Podcast/media name |

#### Example Requests

```bash
# Get all threads
GET /inbox/threads

# Get only accepted responses
GET /inbox/threads?classification=Accepted

# Get conditional responses in inbox
GET /inbox/threads?folder=inbox&classification=Conditional

# Get topic-based rejections
GET /inbox/threads?classification=Topic-based%20rejection

# Get custom classification (not AI category)
GET /inbox/threads?classification=Follow%20up%20needed

# Combine filters: unread conditional responses
GET /inbox/threads?classification=Conditional&unread_only=true

# Search with classification filter
GET /inbox/threads?classification=Accepted&search_query=tech

# Paginate accepted responses
GET /inbox/threads?classification=Accepted&page=2&size=50
```

---

## Admin Inbox Endpoints

### GET `/api/admin/inbox/threads`

Retrieve email threads for a specific admin sending account with optional classification filtering.

#### Authentication
**Required**: Staff session cookie (`pgl_session_id`) with admin/staff privileges

#### Request Parameters

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `account_id` | integer | **Yes** | - | Admin sending account ID |
| `folder` | string | No | `"inbox"` | Email folder (`inbox`, `sent`, `archive`, `all`) |
| `unread_only` | boolean | No | `false` | Show only unread threads |
| `classification` | string | No | `null` | Filter by classification (case-sensitive) |
| `page` | integer | No | `1` | Page number (min: 1) |
| `size` | integer | No | `20` | Page size (min: 1, max: 100) |

#### Response Format

```json
{
  "threads": [
    {
      "thread_id": "xyz789abc",
      "subject": "Re: Podcast guest inquiry",
      "snippet": "We only accept CEOs with...",
      "from_name": "John Smith",
      "from_email": "john@hostpodcast.com",
      "date": "2025-10-20T10:15:00Z",
      "unread": true,
      "starred": false,
      "folder": "inbox",
      "message_count": 2,
      "campaign_id": "uuid-string",
      "media_id": 123,
      "media_name": "Business Leaders Podcast",
      "classification": "Qualification-based rejection"
    }
  ],
  "total": 15,
  "page": 1,
  "size": 20,
  "pages": 1
}
```

#### Response Fields

Same as client inbox response, minus `pitch_id`, `placement_id`, and `has_attachments`.

#### Example Requests

```bash
# Get all threads for account
GET /api/admin/inbox/threads?account_id=1

# Get accepted responses for account
GET /api/admin/inbox/threads?account_id=1&classification=Accepted

# Get conditional responses in inbox folder
GET /api/admin/inbox/threads?account_id=1&folder=inbox&classification=Conditional

# Get unread pay-to-play responses
GET /api/admin/inbox/threads?account_id=1&classification=Pay-to-Play&unread_only=true

# Get custom classification
GET /api/admin/inbox/threads?account_id=2&classification=Needs%20Review

# Paginate results
GET /api/admin/inbox/threads?account_id=1&classification=Accepted&page=1&size=50
```

---

### PATCH `/api/admin/inbox/threads/{thread_id}/classification`

Manually update the classification for a specific thread. **Admin/Staff only.**

#### Authentication
**Required**: Staff session cookie (`pgl_session_id`) with admin/staff privileges

#### URL Parameters

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `thread_id` | string | **Yes** | Nylas thread ID |

#### Request Body

```json
{
  "classification": "Accepted"
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `classification` | string | **Yes** | New classification value (any string) |

**Important**: You can use ANY string value for classification, not just the 8 AI categories. Examples:
- AI categories: `"Accepted"`, `"Conditional"`, `"Topic-based rejection"`
- Custom values: `"Follow up needed"`, `"Needs review"`, `"Archive later"`

#### Response Format

**Success (200 OK)**:
```json
{
  "status": "success",
  "thread_id": "abc123xyz",
  "classification": "Accepted",
  "updated_by": "admin@podcastguestlaunch.com"
}
```

**Error (404 Not Found)**:
```json
{
  "detail": "Thread not found"
}
```

**Error (500 Internal Server Error)**:
```json
{
  "detail": "Error message describing what went wrong"
}
```

#### Example Requests

```bash
# Update to AI classification
PATCH /api/admin/inbox/threads/abc123/classification
Content-Type: application/json

{
  "classification": "Accepted"
}

# Update to custom classification
PATCH /api/admin/inbox/threads/xyz789/classification
Content-Type: application/json

{
  "classification": "Follow up tomorrow"
}

# Fix AI misclassification
PATCH /api/admin/inbox/threads/def456/classification
Content-Type: application/json

{
  "classification": "Conditional"
}
```

#### Use Cases

1. **Correct AI mistakes**: When AI misclassifies an email
2. **Custom workflows**: Add custom classification for team workflows
3. **Bulk categorization**: Programmatically classify multiple threads
4. **Reclassification**: Update classification as conversation evolves
5. **Edge cases**: Manually categorize unusual responses

#### Special Behavior: Pay-to-Play Classification

**Important**: When you manually set classification to "Pay-to-Play", the system automatically:
1. Updates `email_threads.classification` to "Pay-to-Play"
2. **Flags the associated media**: Sets `media.is_paid_to_play = TRUE` in the database
3. Logs the admin action for audit trail

This ensures paid podcasts are permanently flagged for filtering in future workflows, even when manually classified by admins.

---

## Authentication

### Client Endpoints
All `/inbox/*` endpoints require:
- **Cookie**: `pgl_session_id` (client session)
- **User Role**: Client user (person_id associated with campaigns)

### Admin Endpoints
All `/api/admin/inbox/*` endpoints require:
- **Cookie**: `pgl_session_id` (admin/staff session)
- **User Role**: Staff user (admin or staff privileges)

### Authentication Errors

**401 Unauthorized**:
```json
{
  "detail": "Not authenticated"
}
```

**403 Forbidden**:
```json
{
  "detail": "Insufficient permissions"
}
```

---

## Error Handling

### Common Error Responses

#### 400 Bad Request
```json
{
  "detail": "User not properly authenticated"
}
```
**Cause**: Missing person_id or invalid session

#### 404 Not Found
```json
{
  "detail": "Thread not found"
}
```
**Cause**: Thread ID doesn't exist or user doesn't have access

#### 422 Validation Error
```json
{
  "detail": [
    {
      "loc": ["query", "page"],
      "msg": "ensure this value is greater than or equal to 1",
      "type": "value_error.number.not_ge"
    }
  ]
}
```
**Cause**: Invalid parameter values (e.g., page < 1, size > 100)

#### 500 Internal Server Error
```json
{
  "detail": "Database connection error"
}
```
**Cause**: Server-side error (check logs)

---

## Code Examples

### JavaScript/TypeScript (Fetch API)

#### Get Filtered Threads (Client)
```typescript
async function getThreadsByClassification(classification: string, page = 1) {
  const response = await fetch(
    `/inbox/threads?classification=${encodeURIComponent(classification)}&page=${page}&size=20`,
    {
      method: 'GET',
      credentials: 'include', // Include session cookie
      headers: {
        'Content-Type': 'application/json'
      }
    }
  );

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${await response.text()}`);
  }

  return await response.json();
}

// Usage
const acceptedThreads = await getThreadsByClassification('Accepted');
const conditionalThreads = await getThreadsByClassification('Conditional');
const customThreads = await getThreadsByClassification('Follow up needed');
```

#### Get Admin Threads with Filter
```typescript
async function getAdminThreads(
  accountId: number,
  classification?: string,
  page = 1
) {
  const params = new URLSearchParams({
    account_id: accountId.toString(),
    page: page.toString(),
    size: '20'
  });

  if (classification) {
    params.append('classification', classification);
  }

  const response = await fetch(
    `/api/admin/inbox/threads?${params.toString()}`,
    {
      method: 'GET',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json'
      }
    }
  );

  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: ${await response.text()}`);
  }

  return await response.json();
}

// Usage
const allThreads = await getAdminThreads(1);
const acceptedOnly = await getAdminThreads(1, 'Accepted');
const payToPlay = await getAdminThreads(1, 'Pay-to-Play');
```

#### Update Thread Classification (Admin)
```typescript
async function updateClassification(
  threadId: string,
  classification: string
) {
  const response = await fetch(
    `/api/admin/inbox/threads/${threadId}/classification`,
    {
      method: 'PATCH',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ classification })
    }
  );

  if (!response.ok) {
    if (response.status === 404) {
      throw new Error('Thread not found');
    }
    throw new Error(`HTTP ${response.status}: ${await response.text()}`);
  }

  return await response.json();
}

// Usage
await updateClassification('abc123', 'Accepted');
await updateClassification('xyz789', 'Follow up tomorrow');
```

### React Hook Example

```typescript
import { useState, useEffect } from 'react';

interface Thread {
  thread_id: string;
  subject: string;
  classification: string | null;
  from_name: string;
  from_email: string;
  date: string;
  unread: boolean;
  // ... other fields
}

interface ThreadsResponse {
  threads: Thread[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

function useInboxThreads(classification?: string, page = 1) {
  const [data, setData] = useState<ThreadsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);

  useEffect(() => {
    const fetchThreads = async () => {
      try {
        setLoading(true);
        const params = new URLSearchParams({
          page: page.toString(),
          size: '20'
        });

        if (classification) {
          params.append('classification', classification);
        }

        const response = await fetch(`/inbox/threads?${params.toString()}`, {
          credentials: 'include'
        });

        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }

        const result = await response.json();
        setData(result);
        setError(null);
      } catch (err) {
        setError(err instanceof Error ? err : new Error('Unknown error'));
      } finally {
        setLoading(false);
      }
    };

    fetchThreads();
  }, [classification, page]);

  return { data, loading, error };
}

// Usage in component
function InboxPage() {
  const [selectedClassification, setSelectedClassification] = useState<string>('');
  const { data, loading, error } = useInboxThreads(
    selectedClassification || undefined
  );

  if (loading) return <div>Loading...</div>;
  if (error) return <div>Error: {error.message}</div>;

  return (
    <div>
      <select
        value={selectedClassification}
        onChange={(e) => setSelectedClassification(e.target.value)}
      >
        <option value="">All Classifications</option>
        <option value="Accepted">Accepted</option>
        <option value="Conditional">Conditional</option>
        <option value="Topic-based rejection">Topic-based rejection</option>
        <option value="Qualification-based rejection">Qualification-based rejection</option>
        <option value="Identity-based rejection">Identity-based rejection</option>
        <option value="Pay-to-Play">Pay-to-Play</option>
        <option value="No Guests">No Guests</option>
        <option value="Others">Others</option>
      </select>

      <div>
        {data?.threads.map(thread => (
          <div key={thread.thread_id}>
            <h3>{thread.subject}</h3>
            <span className="classification-badge">
              {thread.classification || 'Unclassified'}
            </span>
            <p>{thread.from_name} ({thread.from_email})</p>
          </div>
        ))}
      </div>

      <div>
        Page {data?.page} of {data?.pages} (Total: {data?.total})
      </div>
    </div>
  );
}
```

### cURL Examples

#### Client Inbox - Get Accepted Threads
```bash
curl "https://api.podcastguestlaunch.com/inbox/threads?classification=Accepted&page=1&size=20" \
  -H "Cookie: pgl_session_id=your-session-id" \
  -H "Content-Type: application/json"
```

#### Admin Inbox - Get Conditional Threads
```bash
curl "https://api.podcastguestlaunch.com/api/admin/inbox/threads?account_id=1&classification=Conditional" \
  -H "Cookie: pgl_session_id=your-admin-session-id" \
  -H "Content-Type: application/json"
```

#### Admin - Update Classification
```bash
curl -X PATCH "https://api.podcastguestlaunch.com/api/admin/inbox/threads/abc123/classification" \
  -H "Cookie: pgl_session_id=your-admin-session-id" \
  -H "Content-Type: application/json" \
  -d '{"classification": "Accepted"}'
```

---

## Frontend Implementation Guidelines

### Classification Badge Component

```typescript
interface ClassificationBadgeProps {
  classification: string | null;
}

const CLASSIFICATION_COLORS: Record<string, string> = {
  'Accepted': 'green',
  'Conditional': 'yellow',
  'No Guests': 'red',
  'Identity-based rejection': 'orange',
  'Topic-based rejection': 'orange',
  'Qualification-based rejection': 'orange',
  'Pay-to-Play': 'purple',
  'Others': 'gray'
};

function ClassificationBadge({ classification }: ClassificationBadgeProps) {
  if (!classification) {
    return <span className="badge badge-gray">Unclassified</span>;
  }

  const color = CLASSIFICATION_COLORS[classification] || 'blue';

  return (
    <span className={`badge badge-${color}`}>
      {classification}
    </span>
  );
}
```

### Classification Filter Dropdown

```typescript
const AI_CLASSIFICATIONS = [
  'Accepted',
  'Conditional',
  'No Guests',
  'Identity-based rejection',
  'Topic-based rejection',
  'Qualification-based rejection',
  'Pay-to-Play',
  'Others'
];

function ClassificationFilter({
  value,
  onChange
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">All Classifications</option>
      <optgroup label="AI Classifications">
        {AI_CLASSIFICATIONS.map(cls => (
          <option key={cls} value={cls}>{cls}</option>
        ))}
      </optgroup>
      <optgroup label="Custom">
        <option value="Follow up needed">Follow up needed</option>
        <option value="Archive later">Archive later</option>
      </optgroup>
    </select>
  );
}
```

### Admin Classification Override UI

```typescript
function ClassificationEditor({
  threadId,
  currentClassification,
  onUpdate
}: {
  threadId: string;
  currentClassification: string | null;
  onUpdate: () => void;
}) {
  const [newClassification, setNewClassification] = useState(currentClassification || '');
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    try {
      setSaving(true);
      const response = await fetch(
        `/api/admin/inbox/threads/${threadId}/classification`,
        {
          method: 'PATCH',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ classification: newClassification })
        }
      );

      if (!response.ok) {
        throw new Error('Failed to update classification');
      }

      onUpdate(); // Refresh thread list
      alert('Classification updated successfully');
    } catch (error) {
      alert(`Error: ${error.message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="classification-editor">
      <label>Classification</label>
      <select
        value={newClassification}
        onChange={(e) => setNewClassification(e.target.value)}
        disabled={saving}
      >
        <option value="">None</option>
        {AI_CLASSIFICATIONS.map(cls => (
          <option key={cls} value={cls}>{cls}</option>
        ))}
      </select>

      <input
        type="text"
        placeholder="Or enter custom classification..."
        value={newClassification}
        onChange={(e) => setNewClassification(e.target.value)}
        disabled={saving}
      />

      <button onClick={handleSave} disabled={saving}>
        {saving ? 'Saving...' : 'Update Classification'}
      </button>
    </div>
  );
}
```

---

## Testing Checklist

### Client Inbox Testing
- [ ] Get all threads without filter
- [ ] Filter by each AI classification type
- [ ] Filter by custom classification
- [ ] Combine classification with other filters (folder, unread, search)
- [ ] Test pagination with classification filter
- [ ] Verify null classifications show legacy fallback
- [ ] Test with URL-encoded classification values (spaces, special chars)

### Admin Inbox Testing
- [ ] Get all threads for an account
- [ ] Filter by each AI classification type
- [ ] Filter by custom classification
- [ ] Test unread_only with classification filter
- [ ] Test pagination
- [ ] Verify thread access is properly scoped to account

### Classification Override Testing
- [ ] Update to AI classification
- [ ] Update to custom classification
- [ ] Update to empty string
- [ ] Test with invalid thread ID (should 404)
- [ ] Test without admin privileges (should 403)
- [ ] Verify updated_by field shows correct user

---

## Support & Troubleshooting

### Common Issues

**Issue**: Classification filter returns empty results
- **Solution**: Check case sensitivity - use exact values like `"Accepted"` not `"accepted"`

**Issue**: Old threads show unexpected classification
- **Solution**: Threads without AI classification fall back to legacy logic (`booking_confirmation`, `pitch_response`, `pitch`)

**Issue**: Can't update classification (403 error)
- **Solution**: PATCH endpoint requires admin/staff privileges, not available to regular users

**Issue**: Classification not updating after webhook
- **Solution**: Check webhook logs - classification is saved during draft generation

---

## Changelog

### Version 1.0 (Current)
- Initial release with AI-powered classification
- Support for 8 AI classification categories
- Custom classification values allowed
- Client inbox filtering by classification
- Admin inbox filtering by classification
- Admin manual classification override endpoint

---

## Related Documentation

- `CLASSIFICATION_IMPLEMENTATION_COMPLETE.md` - Full implementation details
- `ADMIN_INBOX_CLASSIFICATION.md` - Admin-specific features
- `CLAUDE.md` - Development guidelines

---

**Questions?** Contact the backend team or check the main documentation files.
