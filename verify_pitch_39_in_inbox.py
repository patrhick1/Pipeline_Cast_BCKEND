#!/usr/bin/env python3
"""
Script to verify that pitch 39 is now visible in the admin inbox.
"""

import asyncio
import os
from dotenv import load_dotenv
from podcast_outreach.database.connection import get_db_pool

# Load environment variables
load_dotenv()

async def verify_pitch_39_in_inbox():
    """Verify pitch 39 is accessible through admin inbox queries."""

    pool = await get_db_pool()
    async with pool.acquire() as conn:

        print("=" * 80)
        print("VERIFYING: Pitch 39 visibility in admin inbox")
        print("=" * 80)

        # The query that the admin inbox endpoint would use
        grant_id = '8d3e3602-61a8-4087-9f63-6f0774be976e'

        print(f"\n[1] Searching for threads with grant_id: {grant_id}")

        # This simulates what the /api/admin/inbox/threads endpoint does
        threads_query = """
            WITH latest_messages AS (
                SELECT DISTINCT ON (et.thread_id)
                    et.thread_id,
                    et.nylas_thread_id,
                    et.subject,
                    et.message_count,
                    et.last_message_at,
                    em.snippet,
                    em.sender_name as from_name,
                    em.sender_email as from_email,
                    em.recipient_emails,
                    em.unread,
                    em.starred,
                    em.folder,
                    em.nylas_message_id
                FROM email_threads et
                INNER JOIN email_messages em ON em.thread_id = et.thread_id
                WHERE em.grant_id = $1
                ORDER BY et.thread_id, em.message_date DESC
            )
            SELECT * FROM latest_messages
            ORDER BY last_message_at DESC
        """

        threads = await conn.fetch(threads_query, grant_id)

        if threads:
            print(f"\n  Found {len(threads)} thread(s) for this admin account:")
            for thread in threads:
                print(f"\n  Thread: {thread['nylas_thread_id']}")
                print(f"    Subject: {thread['subject']}")
                print(f"    From: {thread['from_name']} <{thread['from_email']}>")
                print(f"    To: {thread['recipient_emails']}")
                print(f"    Snippet: {thread['snippet'][:100]}...")
                print(f"    Folder: {thread['folder']}")
                print(f"    Message ID: {thread['nylas_message_id']}")

                # Check if this is our pitch 39
                if thread['nylas_message_id'] == '1996f2888c0955cb':
                    print("    [CONFIRMED] THIS IS PITCH 39!")
        else:
            print("  No threads found for this grant_id")

        # Also check the specific message
        print(f"\n[2] Directly checking for message ID: 1996f2888c0955cb")

        message_query = """
            SELECT
                em.message_id,
                em.nylas_message_id,
                em.thread_id,
                em.sender_email,
                em.recipient_emails,
                em.subject,
                em.folder,
                em.grant_id,
                et.nylas_thread_id,
                et.pitch_id
            FROM email_messages em
            JOIN email_threads et ON em.thread_id = et.thread_id
            WHERE em.nylas_message_id = $1
        """

        message = await conn.fetchrow(message_query, '1996f2888c0955cb')

        if message:
            print("\n  Message found in email_messages table:")
            print(f"    Internal Message ID: {message['message_id']}")
            print(f"    Internal Thread ID: {message['thread_id']}")
            print(f"    Nylas Thread ID: {message['nylas_thread_id']}")
            print(f"    From: {message['sender_email']}")
            print(f"    To: {message['recipient_emails']}")
            print(f"    Subject: {message['subject']}")
            print(f"    Folder: {message['folder']}")
            print(f"    Grant ID: {message['grant_id']}")
            print(f"    Linked Pitch ID: {message['pitch_id']}")

        print("\n" + "=" * 80)
        print("RESULT:")
        print("=" * 80)

        if threads and any(t['nylas_message_id'] == '1996f2888c0955cb' for t in threads):
            print("\n[SUCCESS] Pitch 39 is now visible in the admin inbox!")
            print("\nThe admin can access it via:")
            print("  GET /api/admin/inbox/threads?account_id=3")
            print("  GET /api/admin/inbox/threads/1996f2888c0955cb")
        else:
            print("\n[WARNING] Pitch 39 was added to tables but may not be showing in inbox queries.")
            print("Check that the grant_id matches the admin account being used.")

if __name__ == "__main__":
    asyncio.run(verify_pitch_39_in_inbox())