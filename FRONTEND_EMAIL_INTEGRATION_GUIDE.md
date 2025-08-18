# Frontend Email Integration Guide

## Overview
The unified email system is now complete. All email communication (pitches, replies, composed messages) flows through a single system using the `/inbox/` endpoints.

## Key Changes
- **Single Source of Truth**: All emails are stored in `email_threads` and `email_messages` tables
- **Unified Endpoints**: Use `/inbox/` endpoints for all email operations
- **Folder-based Organization**: Emails are organized by folder (inbox, sent, archive, trash, starred)

## API Endpoints

### 1. Get Email Threads (Main Inbox View)

```javascript
// Get threads by folder
GET /inbox/threads?folder=inbox&limit=20&offset=0

// Available folders:
// - inbox (default)
// - sent 
// - archive
// - trash
// - starred (special: shows starred from all folders)

// Response:
{
  "threads": [
    {
      "thread_id": "nylas_thread_id",
      "subject": "Re: Podcast Collaboration",
      "snippet": "Thank you for reaching out...",
      "from_email": "host@podcast.com",
      "from_name": "John Doe",
      "to_emails": ["client@example.com"],
      "date": "2025-08-17T10:30:00Z",
      "unread": false,
      "starred": true,
      "has_attachments": false,  // Currently always false (feature pending)
      "message_count": 3,
      "pitch_id": 123,  // If related to a pitch
      "placement_id": 456  // If booking confirmed
    }
  ],
  "total": 50,
  "has_more": true
}
```

### 2. Get Thread Details (Full Conversation)

```javascript
GET /inbox/threads/{thread_id}

// Response:
{
  "thread": {
    "thread_id": "nylas_thread_id",
    "subject": "Re: Podcast Collaboration",
    "participants": ["host@podcast.com", "client@example.com"],
    "message_count": 3,
    "has_attachments": false,  // Currently always false (feature pending)
    "pitch_id": 123,
    "placement_id": 456
  },
  "messages": [
    {
      "message_id": "msg_123",
      "sender_email": "client@example.com",
      "sender_name": "Client Name",
      "recipient_emails": ["host@podcast.com"],
      "subject": "Podcast Collaboration",
      "body": "<html>Full email content...</html>",
      "snippet": "I'd love to be on your show...",
      "message_date": "2025-08-16T09:00:00Z",
      "direction": "outbound",
      "folder": "sent",
      "unread": false,
      "starred": false
    },
    {
      "message_id": "msg_124",
      "sender_email": "host@podcast.com",
      "sender_name": "John Doe",
      "recipient_emails": ["client@example.com"],
      "subject": "Re: Podcast Collaboration",
      "body": "<html>Reply content...</html>",
      "snippet": "Thank you for reaching out...",
      "message_date": "2025-08-17T10:30:00Z",
      "direction": "inbound",
      "folder": "inbox",
      "unread": false,
      "starred": true
    }
  ]
}
```

### 3. Thread Actions

```javascript
// Mark as read/unread
POST /inbox/threads/{thread_id}/mark-read
Response: {"status": "success", "messages_updated": 2}

// Star/unstar thread
POST /inbox/threads/{thread_id}/star
Body: {"starred": true}  // Optional, toggles if not provided
Response: {"status": "success", "starred": true}

// Archive thread
POST /inbox/threads/{thread_id}/archive
Response: {"status": "success", "action": "archived"}

// Delete thread (move to trash)
DELETE /inbox/threads/{thread_id}
Response: {"status": "success", "action": "deleted"}
```

### 4. Send Email

```javascript
// Send new email (JSON)
POST /inbox/send-json
Content-Type: application/json
Body: {
  "to": ["recipient@example.com"],
  "subject": "Meeting Follow-up",
  "body": "<html><body>Email content...</body></html>",
  "cc": ["cc@example.com"],  // Optional
  "bcc": ["bcc@example.com"], // Optional
  "grant_id": "grant_123"  // Optional, uses default if not provided
}

// Send with attachments (multipart)
POST /inbox/send
Content-Type: multipart/form-data
Fields:
  - to: JSON string ["recipient@example.com"]
  - subject: "Meeting Follow-up"
  - body: "<html>...</html>"
  - cc: JSON string (optional)
  - bcc: JSON string (optional)
  - grant_id: "grant_123" (optional)
  - attachments: File[] (optional)

Response: {
  "status": "success",
  "message_id": "nylas_msg_id",
  "thread_id": "nylas_thread_id",
  "stored": true  // Confirms saved to database
}
```

### 5. Special Views

```javascript
// Get starred messages across all folders
GET /inbox/threads?folder=starred

// Get sent messages (includes pitched emails)
GET /inbox/threads?folder=sent

// Get archived threads
GET /inbox/threads?folder=archive

// Get deleted threads (trash)
GET /inbox/threads?folder=trash

// Search threads
GET /inbox/threads?search_query=podcast&folder=inbox
```

## Frontend Implementation Examples

### 1. Inbox Component

```javascript
// InboxView.jsx
const InboxView = () => {
  const [folder, setFolder] = useState('inbox');
  const [threads, setThreads] = useState([]);
  const [selectedThread, setSelectedThread] = useState(null);

  // Load threads
  const loadThreads = async () => {
    const response = await fetch(`/inbox/threads?folder=${folder}`);
    const data = await response.json();
    setThreads(data.threads);
  };

  // Load thread details
  const loadThreadDetails = async (threadId) => {
    const response = await fetch(`/inbox/threads/${threadId}`);
    const data = await response.json();
    setSelectedThread(data);
  };

  // Mark as read
  const markAsRead = async (threadId) => {
    await fetch(`/inbox/threads/${threadId}/mark-read`, {
      method: 'POST'
    });
    // Update UI
  };

  // Star/unstar
  const toggleStar = async (threadId, currentStarred) => {
    await fetch(`/inbox/threads/${threadId}/star`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({starred: !currentStarred})
    });
    // Update UI
  };

  // Archive
  const archiveThread = async (threadId) => {
    await fetch(`/inbox/threads/${threadId}/archive`, {
      method: 'POST'
    });
    // Remove from inbox view
  };

  // Delete (move to trash)
  const deleteThread = async (threadId) => {
    await fetch(`/inbox/threads/${threadId}`, {
      method: 'DELETE'
    });
    // Remove from current view
  };

  return (
    <div className="inbox">
      {/* Folder tabs */}
      <div className="folders">
        <button onClick={() => setFolder('inbox')}>Inbox</button>
        <button onClick={() => setFolder('sent')}>Sent</button>
        <button onClick={() => setFolder('starred')}>Starred</button>
        <button onClick={() => setFolder('archive')}>Archive</button>
        <button onClick={() => setFolder('trash')}>Trash</button>
      </div>

      {/* Thread list */}
      <div className="thread-list">
        {threads.map(thread => (
          <ThreadItem
            key={thread.thread_id}
            thread={thread}
            onClick={() => loadThreadDetails(thread.thread_id)}
            onStar={() => toggleStar(thread.thread_id, thread.starred)}
            onArchive={() => archiveThread(thread.thread_id)}
            onDelete={() => deleteThread(thread.thread_id)}
          />
        ))}
      </div>

      {/* Thread details */}
      {selectedThread && (
        <ThreadDetails
          thread={selectedThread.thread}
          messages={selectedThread.messages}
        />
      )}
    </div>
  );
};
```

### 2. Compose Email

```javascript
// ComposeEmail.jsx
const ComposeEmail = () => {
  const sendEmail = async (emailData) => {
    const response = await fetch('/inbox/send-json', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        to: emailData.to.split(',').map(e => e.trim()),
        subject: emailData.subject,
        body: emailData.body,
        cc: emailData.cc ? emailData.cc.split(',').map(e => e.trim()) : null,
        bcc: emailData.bcc ? emailData.bcc.split(',').map(e => e.trim()) : null
      })
    });

    const result = await response.json();
    if (result.status === 'success') {
      // Email sent and stored
      // Navigate to sent folder or thread view
    }
  };
};
```

## Key Points for Frontend

1. **Thread ID**: Always use `nylas_thread_id` for API calls
2. **Folders**: Emails are organized by folder, not separate tables
3. **Starred**: Starred view shows starred emails from ALL folders
4. **Pitches**: Sent pitches appear in "sent" folder with `pitch_id`
5. **Replies**: Inbound replies automatically create placements
6. **Real-time**: Webhooks update database immediately

## Migration Checklist

- [ ] Update thread list to use `/inbox/threads`
- [ ] Update thread details to use `/inbox/threads/{id}`
- [ ] Update folder navigation (inbox, sent, starred, archive, trash)
- [ ] Update star/unstar to use new endpoint
- [ ] Update mark read/unread to use new endpoint
- [ ] Update archive to use new endpoint
- [ ] Add delete functionality
- [ ] Update compose to store in database
- [ ] Remove old `/email-threads/` endpoint calls

## Folder Logic

```javascript
// How folders work:
folder=inbox    → Shows emails with folder='inbox'
folder=sent     → Shows emails with folder='sent' (includes pitches)
folder=starred  → Shows emails with starred=true (any folder)
folder=archive  → Shows emails with folder='archive'
folder=trash    → Shows emails with folder='trash'

// Special cases:
- Pitched emails: folder='sent' AND pitch_id IS NOT NULL
- Replies from hosts: folder='inbox' AND is_reply=true
- Bookings confirmed: placement_id IS NOT NULL
```

## Testing

```bash
# Test getting threads
curl http://localhost:8000/inbox/threads?folder=inbox

# Test marking as read
curl -X POST http://localhost:8000/inbox/threads/{thread_id}/mark-read

# Test starring
curl -X POST http://localhost:8000/inbox/threads/{thread_id}/star \
  -H "Content-Type: application/json" \
  -d '{"starred": true}'

# Test archiving
curl -X POST http://localhost:8000/inbox/threads/{thread_id}/archive

# Test deleting
curl -X DELETE http://localhost:8000/inbox/threads/{thread_id}

# Test sending email
curl -X POST http://localhost:8000/inbox/send-json \
  -H "Content-Type: application/json" \
  -d '{
    "to": ["test@example.com"],
    "subject": "Test",
    "body": "<html><body>Test email</body></html>"
  }'
```

## Notes

- All endpoints require authentication (Bearer token)
- Emails are soft-deleted (moved to trash, not permanently deleted)
- Webhook events automatically update the database
- The system tracks full conversation threads
- Automatic placement creation when podcast hosts reply