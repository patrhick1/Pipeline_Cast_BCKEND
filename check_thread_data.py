#!/usr/bin/env python3
"""Check if thread exists and what table has the data"""

import psycopg2
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

def check_thread_data(thread_id):
    """Check where the thread data exists"""
    try:
        conn = psycopg2.connect(
            dbname=os.environ.get("PGDATABASE"),
            user=os.environ.get("PGUSER"),
            password=os.environ.get("PGPASSWORD"),
            host=os.environ.get("PGHOST"),
            port=os.environ.get("PGPORT")
        )
        
        cursor = conn.cursor()
        
        # Check if inbox_messages table exists
        cursor.execute("""
            SELECT EXISTS (
                SELECT FROM information_schema.tables 
                WHERE table_name = 'inbox_messages'
            );
        """)
        inbox_table_exists = cursor.fetchone()[0]
        print(f"inbox_messages table exists: {inbox_table_exists}")
        
        # Check if email_threads table has this thread
        cursor.execute("""
            SELECT thread_id, nylas_thread_id, subject, message_count
            FROM email_threads 
            WHERE nylas_thread_id = %s;
        """, (thread_id,))
        
        thread_data = cursor.fetchone()
        if thread_data:
            print(f"\nFound thread in email_threads:")
            print(f"  Internal ID: {thread_data[0]}")
            print(f"  Nylas ID: {thread_data[1]}")
            print(f"  Subject: {thread_data[2]}")
            print(f"  Message count: {thread_data[3]}")
            
            # Check for messages in email_messages
            cursor.execute("""
                SELECT COUNT(*), 
                       bool_or(body_text IS NOT NULL) as has_body_text,
                       bool_or(body_html IS NOT NULL) as has_body_html
                FROM email_messages 
                WHERE thread_id = %s;
            """, (thread_data[0],))
            
            msg_data = cursor.fetchone()
            print(f"\nMessages in email_messages table:")
            print(f"  Count: {msg_data[0]}")
            print(f"  Has body_text: {msg_data[1]}")
            print(f"  Has body_html: {msg_data[2]}")
            
            # Get sample message
            cursor.execute("""
                SELECT sender_email, sender_name, subject, 
                       substring(body_text, 1, 100) as text_preview
                FROM email_messages 
                WHERE thread_id = %s
                ORDER BY message_date DESC
                LIMIT 1;
            """, (thread_data[0],))
            
            sample = cursor.fetchone()
            if sample:
                print(f"\nLatest message:")
                print(f"  From: {sample[1]} <{sample[0]}>")
                print(f"  Subject: {sample[2]}")
                print(f"  Text preview: {sample[3]}...")
            
        else:
            print(f"\nThread {thread_id} NOT found in email_threads table")
        
        # Check if inbox_messages has any data
        if inbox_table_exists:
            cursor.execute("""
                SELECT COUNT(*) FROM inbox_messages WHERE thread_id = %s;
            """, (thread_id,))
            inbox_count = cursor.fetchone()[0]
            print(f"\nMessages in inbox_messages table: {inbox_count}")
        
        cursor.close()
        conn.close()
        
    except psycopg2.Error as e:
        print(f"Database error: {e}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    thread_id = "198a9d15a93e9458"
    print(f"Checking data for thread: {thread_id}")
    print("=" * 60)
    check_thread_data(thread_id)