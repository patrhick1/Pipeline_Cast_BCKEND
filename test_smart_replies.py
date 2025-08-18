#!/usr/bin/env python3
"""Test the smart replies endpoint"""

import asyncio
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from podcast_outreach.database.connection import get_db_async
from podcast_outreach.api.routers.inbox import get_smart_replies
from fastapi import HTTPException

async def test_smart_replies():
    """Test smart replies for a specific thread"""
    thread_id = "198a9d15a93e9458"
    
    try:
        print(f"Testing smart replies for thread: {thread_id}")
        result = await get_smart_replies(thread_id)
        print(f"Success! Result:")
        print(f"  Thread ID: {result['thread_id']}")
        print(f"  Replies: {result['replies']}")
        return result
    except HTTPException as e:
        print(f"HTTP Error {e.status_code}: {e.detail}")
    except Exception as e:
        print(f"Error: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(test_smart_replies())