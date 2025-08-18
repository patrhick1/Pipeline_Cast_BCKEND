#!/usr/bin/env python3
"""Fix recipient_emails for messages where raw_message has the data"""

import psycopg2
import os
from dotenv import load_dotenv
import json

# Load environment variables
load_dotenv()

def fix_recipient_emails():
    """Extract and fix recipient emails from raw_message data"""
    try:
        conn = psycopg2.connect(
            dbname=os.environ.get("PGDATABASE"),
            user=os.environ.get("PGUSER"),
            password=os.environ.get("PGPASSWORD"),
            host=os.environ.get("PGHOST"),
            port=os.environ.get("PGPORT")
        )
        
        cursor = conn.cursor()
        
        # Find messages with null recipients but raw_message data
        cursor.execute("""
            SELECT 
                message_id,
                nylas_message_id,
                raw_message::text
            FROM email_messages 
            WHERE recipient_emails IS NULL 
            AND raw_message IS NOT NULL
        """)
        
        messages_to_fix = cursor.fetchall()
        print(f"Found {len(messages_to_fix)} messages with null recipients but raw data")
        
        fixed_count = 0
        for msg_id, nylas_id, raw_json in messages_to_fix:
            try:
                raw = json.loads(raw_json)
                
                # Extract recipient emails
                to_emails = []
                cc_emails = []
                bcc_emails = []
                
                if 'to' in raw and raw['to']:
                    to_emails = [r['email'] for r in raw['to'] if 'email' in r]
                
                if 'cc' in raw and raw['cc']:
                    cc_emails = [r['email'] for r in raw['cc'] if 'email' in r]
                    
                if 'bcc' in raw and raw['bcc']:
                    bcc_emails = [r['email'] for r in raw['bcc'] if 'email' in r]
                
                # Update the message
                cursor.execute("""
                    UPDATE email_messages 
                    SET 
                        recipient_emails = %s,
                        cc_emails = %s,
                        bcc_emails = %s
                    WHERE message_id = %s
                """, (
                    to_emails if to_emails else None,
                    cc_emails if cc_emails else None,
                    bcc_emails if bcc_emails else None,
                    msg_id
                ))
                
                print(f"Fixed message {msg_id} (Nylas: {nylas_id})")
                print(f"  To: {to_emails}")
                print(f"  CC: {cc_emails}")
                print(f"  BCC: {bcc_emails}")
                fixed_count += 1
                
            except Exception as e:
                print(f"Error fixing message {msg_id}: {e}")
        
        conn.commit()
        print(f"\nSuccessfully fixed {fixed_count} messages")
        
        # Verify the fix
        cursor.execute("""
            SELECT 
                message_id,
                recipient_emails,
                cc_emails
            FROM email_messages 
            WHERE nylas_message_id = '198b3f0662bbef83'
        """)
        
        result = cursor.fetchone()
        if result:
            print(f"\nVerification - Message now has:")
            print(f"  Recipients: {result[1]}")
            print(f"  CC: {result[2]}")
        
        cursor.close()
        conn.close()
        
    except psycopg2.Error as e:
        print(f"Database error: {e}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    fix_recipient_emails()