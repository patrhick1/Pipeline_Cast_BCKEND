#!/usr/bin/env python3
"""Check what's saved in the database for a specific conversation"""

import asyncio
import asyncpg
import json
import os
from dotenv import load_dotenv

load_dotenv()

async def check_db():
    conn = await asyncpg.connect(os.getenv('DATABASE_URL'))
    try:
        # Check the latest conversation
        conv_id = 'b57c130b-7899-4e5f-b759-b983090459f4'
        
        query = """
        SELECT extracted_data, conversation_metadata 
        FROM chatbot_conversations 
        WHERE conversation_id = $1::uuid
        """
        
        data = await conn.fetchrow(query, conv_id)
        if data:
            extracted = json.loads(data['extracted_data'])
            metadata = json.loads(data['conversation_metadata'])
            
            print(f"[INFO] Conversation {conv_id}")
            print(f"\n[METADATA]")
            print(f"  buckets_filled: {metadata.get('buckets_filled', 0)}")
            print(f"  linkedin_analysis_complete: {metadata.get('linkedin_analysis_complete', False)}")
            
            print(f"\n[EXTRACTED DATA FIELDS]")
            important_fields = [
                'current_role', 'company', 'linkedin_url', 'email',
                'professional_bio', 'full_name', 'expertise_keywords'
            ]
            
            for field in important_fields:
                value = extracted.get(field, 'NOT FOUND')
                if value != 'NOT FOUND' and isinstance(value, str) and len(value) > 50:
                    value = value[:50] + '...'
                print(f"  {field}: {value}")
            
            print(f"\n[ALL FIELDS IN EXTRACTED_DATA]")
            for key in sorted(extracted.keys()):
                print(f"  - {key}")
        else:
            print(f"Conversation {conv_id} not found")
            
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(check_db())