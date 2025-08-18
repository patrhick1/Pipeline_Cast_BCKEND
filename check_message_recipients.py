#!/usr/bin/env python3
"""Check why recipient_emails is null"""

import psycopg2
import os
from dotenv import load_dotenv
import json

# Load environment variables
load_dotenv()

def check_message_recipients():
    """Check recipient data for messages"""
    try:
        conn = psycopg2.connect(
            dbname=os.environ.get("PGDATABASE"),
            user=os.environ.get("PGUSER"),
            password=os.environ.get("PGPASSWORD"),
            host=os.environ.get("PGHOST"),
            port=os.environ.get("PGPORT")
        )
        
        cursor = conn.cursor()
        
        # Check the specific message
        cursor.execute("""
            SELECT 
                message_id,
                nylas_message_id,
                sender_email,
                recipient_emails,
                cc_emails,
                bcc_emails,
                direction,
                raw_message::text
            FROM email_messages 
            WHERE nylas_message_id = '198b3f0662bbef83'
        """)
        
        result = cursor.fetchone()
        if result:
            print("Message found:")
            print(f"  Message ID: {result[0]}")
            print(f"  Nylas Message ID: {result[1]}")
            print(f"  Sender: {result[2]}")
            print(f"  Recipients: {result[3]}")
            print(f"  CC: {result[4]}")
            print(f"  BCC: {result[5]}")
            print(f"  Direction: {result[6]}")
            
            # Check if raw_message has recipient data
            if result[7]:
                try:
                    raw = json.loads(result[7])
                    print("\nRaw message data:")
                    if 'to' in raw:
                        print(f"  To field in raw: {raw['to']}")
                    if 'cc' in raw:
                        print(f"  CC field in raw: {raw['cc']}")
                    if 'from' in raw:
                        print(f"  From field in raw: {raw['from']}")
                except:
                    print("  Could not parse raw_message JSON")
        else:
            print("Message not found")
        
        # Check all messages in the thread
        cursor.execute("""
            SELECT 
                em.message_id,
                em.direction,
                em.sender_email,
                em.recipient_emails,
                et.nylas_thread_id
            FROM email_messages em
            JOIN email_threads et ON em.thread_id = et.thread_id
            WHERE et.nylas_thread_id = '198a9d15a93e9458'
            ORDER BY em.message_date
        """)
        
        print("\n\nAll messages in thread 198a9d15a93e9458:")
        print("-" * 60)
        for row in cursor.fetchall():
            print(f"Message {row[0]}:")
            print(f"  Direction: {row[1]}")
            print(f"  Sender: {row[2]}")
            print(f"  Recipients: {row[3]}")
        
        cursor.close()
        conn.close()
        
    except psycopg2.Error as e:
        print(f"Database error: {e}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_message_recipients()