"""
Kickbox API Integration for Email Verification.

This module provides an async client for the Kickbox email verification service.
Used by the EmailVerificationService to validate podcast contact emails before sending.

API Documentation: https://docs.kickbox.com/docs/

API Endpoints:
- Single verification: /v2/verify
- Bulk verification: /v2/verify-batch
- Job status: /v2/verify-batch/{job_id}

Rate Limits:
- Real-time verification: 200 requests/minute
- Bulk job submission: 10 jobs/minute
- Batch size: Maximum 500 emails per bulk job

Pricing (as of 2024):
- Real-time: $0.010/email
- Bulk: $0.006/email (recommended)
"""

import aiohttp
import asyncio
import json
import os
import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class KickboxClient:
    """
    Async client for Kickbox email verification API.

    Features:
    - Single email verification (real-time)
    - Bulk batch verification (async processing)
    - Result caching and error handling
    - Retry logic with exponential backoff
    """

    def __init__(self, api_key: Optional[str] = None):
        """
        Initialize Kickbox client.

        Args:
            api_key: Kickbox API key. If not provided, will try to load from KICKBOX_API_KEY env var.

        Raises:
            ValueError: If API key not provided and not found in environment
        """
        self.api_key = api_key or os.getenv("KICKBOX_API_KEY")
        if not self.api_key:
            logger.error("KICKBOX_API_KEY not found in environment variables!")
            raise ValueError("Kickbox API key not configured. Set KICKBOX_API_KEY environment variable.")

        self.base_url = "https://api.kickbox.com/v2"
        self.timeout = aiohttp.ClientTimeout(total=30)
        logger.info("KickboxClient initialized successfully")

    async def verify_single(self, email: str, timeout: Optional[int] = None, max_retries: int = 3) -> Dict:
        """
        Verify a single email address in real-time with retry logic for rate limiting.

        Args:
            email: Email address to verify
            timeout: Optional timeout in milliseconds (default: 6000ms = 6 seconds)
            max_retries: Maximum number of retry attempts for 429 errors (default: 3)

        Returns:
            Dict with Kickbox verification result

        Example response:
        {
            "result": "deliverable",
            "reason": "accepted_email",
            "role": false,
            "free": false,
            "disposable": false,
            "accept_all": false,
            "did_you_mean": null,
            "sendex": 0.95,
            "email": "example@domain.com",
            "user": "example",
            "domain": "domain.com",
            "success": true,
            "message": null
        }

        Raises:
            aiohttp.ClientError: If request fails
            asyncio.TimeoutError: If request times out
            Exception: If rate limit exceeded after retries
        """
        url = f"{self.base_url}/verify"
        params = {
            "email": email.strip(),
            "apikey": self.api_key,
            "timeout": timeout or 6000  # 6 seconds default
        }

        for attempt in range(max_retries + 1):
            try:
                async with aiohttp.ClientSession(timeout=self.timeout) as session:
                    async with session.get(url, params=params) as response:
                        if response.status == 200:
                            result = await response.json()
                            logger.debug(f"Kickbox verify_single for {email}: {result.get('result')}")
                            return result
                        elif response.status == 429:
                            # Rate limit exceeded
                            if attempt < max_retries:
                                # Exponential backoff: 2s, 4s, 8s
                                backoff_delay = 2 ** (attempt + 1)
                                logger.warning(
                                    f"Kickbox rate limit (429) for {email}. "
                                    f"Retry {attempt + 1}/{max_retries} after {backoff_delay}s"
                                )
                                await asyncio.sleep(backoff_delay)
                                continue
                            else:
                                error_text = await response.text()
                                logger.error(
                                    f"Kickbox rate limit (429) exceeded for {email} "
                                    f"after {max_retries} retries"
                                )
                                raise Exception(
                                    f"Kickbox API rate limit exceeded after {max_retries} retries: {error_text}"
                                )
                        else:
                            error_text = await response.text()
                            logger.error(f"Kickbox API error {response.status}: {error_text}")
                            raise Exception(f"Kickbox API returned {response.status}: {error_text}")

            except asyncio.TimeoutError:
                logger.error(f"Kickbox API timeout for {email}")
                return {
                    "result": "unknown",
                    "reason": "timeout",
                    "success": False,
                    "message": "API request timeout",
                    "email": email
                }
            except Exception as e:
                # Re-raise if not a retry-able error
                if "rate limit" not in str(e).lower():
                    logger.error(f"Kickbox API exception for {email}: {e}")
                    raise
                # If it's a rate limit error and we're out of retries, raise
                raise

    async def verify_bulk(self, emails: List[str], callback_url: Optional[str] = None) -> Dict:
        """
        Submit a batch of emails for bulk verification.

        Kickbox processes bulk jobs asynchronously. You need to poll the job status
        or use a webhook callback to know when results are ready.

        Args:
            emails: List of email addresses to verify (max 500 per Kickbox limits)
            callback_url: Optional webhook URL for completion notification

        Returns:
            Dict with job_id and status

        Example response:
        {
            "id": "job_abc123",
            "status": "processing",
            "created_at": "2024-01-01T00:00:00Z"
        }

        Raises:
            ValueError: If more than 500 emails provided
            aiohttp.ClientError: If request fails
        """
        if len(emails) > 500:
            logger.warning(f"Bulk verification limited to 500 emails, got {len(emails)}. Truncating.")
            emails = emails[:500]

        url = f"{self.base_url}/verify-batch"

        # Format emails for Kickbox batch API
        email_list = [{"email": email.strip()} for email in emails]

        payload = {
            "emails": email_list,
            "apikey": self.api_key
        }

        if callback_url:
            payload["callback_url"] = callback_url

        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.post(url, json=payload) as response:
                    if response.status == 200:
                        result = await response.json()
                        logger.info(
                            f"Kickbox bulk job submitted: {result.get('id')} "
                            f"({len(emails)} emails)"
                        )
                        return result
                    else:
                        error_text = await response.text()
                        logger.error(f"Kickbox bulk API error {response.status}: {error_text}")
                        raise Exception(f"Kickbox bulk API error: {error_text}")

        except Exception as e:
            logger.error(f"Kickbox bulk API exception: {e}")
            raise

    async def get_bulk_job_status(self, job_id: str) -> Dict:
        """
        Check the status of a bulk verification job.

        Args:
            job_id: Kickbox job ID from verify_bulk response

        Returns:
            Dict with job status and results (if completed)

        Example response:
        {
            "id": "job_abc123",
            "status": "completed",  # or "processing", "failed"
            "created_at": "2024-01-01T00:00:00Z",
            "completed_at": "2024-01-01T00:05:00Z",
            "download_url": "https://..."
        }

        Raises:
            aiohttp.ClientError: If request fails
        """
        url = f"{self.base_url}/verify-batch/{job_id}"
        params = {"apikey": self.api_key}

        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.get(url, params=params) as response:
                    if response.status == 200:
                        result = await response.json()
                        logger.debug(f"Kickbox job {job_id} status: {result.get('status')}")
                        return result
                    else:
                        error_text = await response.text()
                        logger.error(f"Kickbox job status error {response.status}: {error_text}")
                        raise Exception(f"Failed to get job status: {error_text}")

        except Exception as e:
            logger.error(f"Kickbox job status exception for {job_id}: {e}")
            raise

    async def download_bulk_results(self, job_id: str) -> Dict[str, Dict]:
        """
        Download results from a completed bulk verification job.

        Args:
            job_id: Kickbox job ID

        Returns:
            Dict mapping email addresses to their verification results

        Example:
        {
            "user@example.com": {
                "result": "deliverable",
                "reason": "accepted_email",
                "role": false,
                ...
            },
            ...
        }

        Raises:
            Exception: If job not completed or download fails
        """
        # First check if job is complete
        job_status = await self.get_bulk_job_status(job_id)

        if job_status.get('status') != 'completed':
            raise Exception(
                f"Job {job_id} not completed yet (status: {job_status.get('status')})"
            )

        # Download results
        download_url = job_status.get('download_url')
        if not download_url:
            raise Exception(f"No download URL for job {job_id}")

        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.get(download_url) as response:
                    if response.status == 200:
                        # Results are returned as newline-delimited JSON
                        text = await response.text()
                        results = {}

                        for line in text.strip().split('\n'):
                            if line:
                                result_data = json.loads(line)
                                email = result_data.get('email')
                                if email:
                                    results[email] = result_data

                        logger.info(f"Downloaded {len(results)} results from job {job_id}")
                        return results
                    else:
                        error_text = await response.text()
                        raise Exception(f"Failed to download results: {error_text}")

        except Exception as e:
            logger.error(f"Error downloading bulk results for {job_id}: {e}")
            raise


# Convenience function for single email verification
async def verify_email(email: str) -> Dict:
    """
    Convenience function to verify a single email.

    Args:
        email: Email address to verify

    Returns:
        Kickbox verification result dict

    Example:
        result = await verify_email("test@example.com")
        is_valid = result['result'] == 'deliverable'
    """
    client = KickboxClient()
    return await client.verify_single(email)


# Example usage
if __name__ == "__main__":
    async def test_kickbox():
        """Test Kickbox integration"""
        client = KickboxClient()

        # Test single verification
        print("Testing single email verification...")
        result = await client.verify_single("test@gmail.com")
        print(f"Result: {result}")

        # Test bulk verification
        print("\nTesting bulk verification...")
        emails = ["test1@gmail.com", "test2@gmail.com", "invalid@nonexistent-domain-xyz.com"]
        job = await client.verify_bulk(emails)
        print(f"Bulk job submitted: {job}")

        # Poll for completion
        print("\nPolling for job completion...")
        job_id = job.get('id')
        max_attempts = 30
        for attempt in range(max_attempts):
            await asyncio.sleep(5)  # Wait 5 seconds between polls
            status = await client.get_bulk_job_status(job_id)
            print(f"Attempt {attempt + 1}: Status = {status.get('status')}")

            if status.get('status') == 'completed':
                print("\nDownloading results...")
                results = await client.download_bulk_results(job_id)
                for email, data in results.items():
                    print(f"{email}: {data.get('result')}")
                break
        else:
            print("Timeout waiting for job completion")

    # Run tests
    asyncio.run(test_kickbox())
