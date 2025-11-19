# podcast_outreach/services/media/transcriber.py

import aiohttp
import requests
import logging
import os
import tempfile
from typing import Optional, List, Tuple, Dict, Any
import asyncio
import base64
from pathlib import Path
import pydub
from pydub import AudioSegment
import google.generativeai as genai
import subprocess
import json
from google.api_core.exceptions import ResourceExhausted, ServiceUnavailable, DeadlineExceeded, InternalServerError
from urllib.parse import urlparse
import time
import functools
import uuid
import contextlib
import random

# Custom exception for permanent audio errors
class AudioNotFoundError(Exception):
    """Raised when audio URL returns 404 or other permanent error"""
    pass

# Project-specific imports
from podcast_outreach.database.queries import episodes as episode_queries, media as media_queries, campaigns as campaign_queries
from podcast_outreach.services.ai.openai_client import OpenAIService
from podcast_outreach.services.matches.match_creation import MatchCreationService
from podcast_outreach.services.enrichment.quality_score import QualityService
from podcast_outreach.database.models.media_models import EnrichedPodcastProfile
from podcast_outreach.config import ORCHESTRATOR_CONFIG, FFMPEG_PATH, FFPROBE_PATH
from podcast_outreach.utils.memory_monitor import check_memory_usage, memory_guard, cleanup_memory, get_memory_info

logger = logging.getLogger(__name__)

# --- Global Concurrency Control ---
GLOBAL_TRANSCRIPTION_SEMAPHORE = asyncio.Semaphore(int(os.getenv("GLOBAL_TRANSCRIPTION_LIMIT", "2")))  # Reduced from 5 to 2 for memory stability
DOWNLOAD_SEMAPHORE = asyncio.Semaphore(int(os.getenv("MAX_CONCURRENT_DOWNLOADS", "1")))  # Reduced from 3 to 1 to prevent memory spikes

# --- Global FFmpeg/FFprobe Configuration ---
if FFMPEG_PATH and os.path.exists(FFMPEG_PATH):
    AudioSegment.converter = FFMPEG_PATH
    logger.info(f"Using ffmpeg at: {FFMPEG_PATH}")
else:
    logger.warning(f"ffmpeg not found at configured path or path not set. Using system default if available.")

if FFPROBE_PATH and os.path.exists(FFPROBE_PATH):
    pydub.utils.get_prober_name = lambda: FFPROBE_PATH
    logger.info(f"Using ffprobe at: {FFPROBE_PATH}")
else:
    logger.warning(f"ffprobe not found at configured path or path not set. Using system default if available.")


@contextlib.contextmanager
def temp_audio_file(suffix=".mp3"):
    """Context manager for temporary audio files with guaranteed cleanup."""
    tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    tmp_path = tmp_file.name
    tmp_file.close()
    try:
        yield tmp_path
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
                logger.debug(f"Cleaned up temp file: {tmp_path}")
            except Exception as e:
                logger.error(f"Failed to clean up temp file {tmp_path}: {e}")


class MediaTranscriber:
    """Utility class for downloading and transcribing podcast audio using Gemini."""

    MAX_RETRIES = 3
    RETRY_DELAY = 5
    MAX_CHUNK_CONCURRENCY = int(os.getenv("CHUNK_CONCURRENCY", "2"))  # Reduced from 5 to 2 for memory stability
    MAX_SINGLE_CHUNK_DURATION_MINUTES = 59 # Gemini 2.5 has a 1-hour limit per file
    DEFAULT_CHUNK_MINUTES = 45
    DEFAULT_OVERLAP_SECONDS = 30
    MAX_TRANSCRIPT_CHARS_FOR_EMBEDDING = 10000
    MEMORY_AWARE_PROCESSING = os.getenv("MEMORY_AWARE_PROCESSING", "true").lower() == "true"
    SEQUENTIAL_MEMORY_THRESHOLD = float(os.getenv("SEQUENTIAL_MEMORY_THRESHOLD", "70.0"))  # Lowered from 80 to 70 for earlier sequential processing

    def __init__(self, api_key: Optional[str] = None):
        self._model: Optional[genai.GenerativeModel] = None
        self._api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self._api_key:
            raise ValueError("GEMINI_API_KEY is required.")
        
        self._openai_service = OpenAIService()
        self._gemini_api_semaphore = asyncio.Semaphore(int(os.getenv("GEMINI_API_CONCURRENCY", "2")))  # Reduced from 5 to 2 for memory stability
        self._setup_gemini_api()
        logger.info("MediaTranscriber initialized.")

    def _setup_gemini_api(self):
        # CRITICAL FIX: Use grpc transport to bypass broken discovery API
        # The v1beta discovery API changed media.upload() to require ragStoreName parameter
        # Using grpc transport bypasses the discovery API and uses proper protobuf client
        genai.configure(api_key=self._api_key, transport='grpc')
        self._model = genai.GenerativeModel('gemini-2.0-flash')
        logger.info("Gemini 2.0 Flash configured for MediaTranscriber with grpc transport.")

    async def download_audio(self, url: str, episode_id: Optional[int] = None) -> Optional[Tuple[str, bool]]:
        """Download audio file from URL using a fallback approach.
        
        Returns:
            Tuple of (file_path, needs_compression) or None
        
        Raises:
            AudioNotFoundError: If the audio URL returns 404 (file not found)
        """
        async with DOWNLOAD_SEMAPHORE:
            return await asyncio.to_thread(self._download_audio_sync, url)

    def _download_audio_sync(self, url: str) -> Optional[Tuple[str, bool]]:
        """Synchronous download using requests library with proper cleanup.

        Returns:
            Tuple of (file_path, needs_compression) or None if download fails

        Raises:
            ValueError: If the URL appears to point to an image instead of audio
        """
        # CRITICAL FIX: Validate URL before attempting download to prevent downloading images
        IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg', '.ico'}
        AUDIO_EXTENSIONS = {'.mp3', '.wav', '.m4a', '.aac', '.ogg', '.flac', '.mp4', '.opus', '.wma'}

        parsed_url = urlparse(url)

        # Extract extension from path (handles query parameters correctly)
        # e.g., "file.mp3?dest-id=123" -> ".mp3"
        path_without_query = parsed_url.path
        file_extension = os.path.splitext(path_without_query)[1].lower()

        # REJECT: Explicit image extensions
        if file_extension in IMAGE_EXTENSIONS:
            error_msg = f"Rejected download - URL points to an image file: {url} (extension: {file_extension})"
            logger.error(error_msg)
            raise ValueError(error_msg)

        # Check for image path patterns (high confidence these are images)
        path_lower = path_without_query.lower()
        image_path_patterns = [
            'imglogo', 'ep-logo', 'artwork', 'cover', 'thumbnail',
            '/image/', '/img/', '/logo/', '/photo/', '/picture/',
            '/artworks/', '/covers/', '/thumbnails/'
        ]

        if any(pattern in path_lower for pattern in image_path_patterns):
            # Double-check: if we have a clear audio extension, allow it
            if file_extension not in AUDIO_EXTENSIONS:
                error_msg = f"Rejected download - URL contains image path pattern: {url}"
                logger.error(error_msg)
                raise ValueError(error_msg)
            else:
                logger.warning(f"URL has image path pattern but audio extension '{file_extension}', allowing: {url}")

        # Default to .mp3 if no extension (CDN URLs often have no extension)
        if not file_extension:
            file_extension = ".mp3"
            logger.debug(f"URL has no extension (CDN URL), defaulting to .mp3: {url}")

        tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=file_extension)
        tmp_path = tmp_file.name
        tmp_file.close()

        session = requests.Session()
        session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        })

        download_successful = False
        needs_compression = False

        try:
            # Check file size BEFORE download
            head_resp = session.head(url, allow_redirects=True, timeout=30)
            logger.info(f"HEAD request status: {head_resp.status_code}, final URL: {head_resp.url}")

            # Check Content-Length if available
            content_length = head_resp.headers.get('content-length')
            if content_length:
                file_size_mb = int(content_length) / (1024 * 1024)
                COMPRESS_THRESHOLD_MB = int(os.getenv("COMPRESS_THRESHOLD_MB", "500"))
                MAX_DOWNLOAD_SIZE_MB = int(os.getenv("MAX_DOWNLOAD_SIZE_MB", "2000"))  # 2GB absolute max

                # CRITICAL FIX: Reject files >2GB BEFORE downloading
                if file_size_mb > MAX_DOWNLOAD_SIZE_MB:
                    error_msg = f"File too large for processing: {file_size_mb:.1f} MB (max: {MAX_DOWNLOAD_SIZE_MB} MB)"
                    logger.error(f"Rejecting download from {url}: {error_msg}")
                    raise ValueError(error_msg)

                # Files >500MB will be compressed after download
                if file_size_mb > COMPRESS_THRESHOLD_MB:
                    logger.info(f"File size {file_size_mb:.1f} MB exceeds threshold {COMPRESS_THRESHOLD_MB} MB - will compress after download")
                    needs_compression = True

                logger.info(f"File size from HEAD: {file_size_mb:.1f} MB")
            
            # Download the file
            response = session.get(url, allow_redirects=True, timeout=600, stream=True)
            response.raise_for_status()
            
            logger.info(f"Download response status: {response.status_code}, content-type: {response.headers.get('content-type', 'unknown')}")
            
            # Download in chunks
            total_size = int(response.headers.get('content-length', 0))
            downloaded = 0
            
            with open(tmp_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total_size > 0 and downloaded % (5 * 1024 * 1024) == 0:  # Log every 5MB
                            progress = (downloaded / total_size) * 100
                            logger.debug(f"Download progress: {progress:.1f}% ({downloaded}/{total_size} bytes)")
            
            # Validate downloaded file
            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) < 1024:
                raise ValueError(f"Downloaded file is too small or doesn't exist: {tmp_path}")
            
            file_size = os.path.getsize(tmp_path)
            logger.info(f"Successfully downloaded audio from {url} to {tmp_path} (size: {file_size} bytes)")
            
            download_successful = True
            return (tmp_path, needs_compression)
            
        except requests.exceptions.HTTPError as e:
            logger.error(f"HTTP error downloading from {url}: {e}")
            if hasattr(e, 'response'):
                if e.response.status_code == 404:
                    logger.error(f"404 Not Found - Audio file does not exist at URL: {url}")
                    raise AudioNotFoundError(f"Audio not found (404): {url}")
                elif e.response.status_code == 403:
                    logger.error("403 Forbidden - access denied")
            return None
            
        except Exception as e:
            logger.error(f"Error downloading audio from {url}: {e}")
            return None
            
        finally:
            session.close()
            
            # CRITICAL FIX: Always clean up temp file if download wasn't successful
            if not download_successful and tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                    logger.debug(f"Cleaned up failed download temp file: {tmp_path}")
                except Exception as cleanup_error:
                    logger.error(f"Failed to clean up temp file {tmp_path}: {cleanup_error}")

    async def _refresh_episode_audio_url(self, episode_id: int) -> Optional[str]:
        """
        Attempts to refresh the audio URL for an episode by re-fetching from the source API.
        This is useful when URLs expire (common with Acast and other dynamic hosting services).
        """
        try:
            from podcast_outreach.services.media.episode_handler import EpisodeHandlerService
            from podcast_outreach.database.queries import episodes as episode_queries, media as media_queries
            from podcast_outreach.database.connection import get_db_pool
            
            pool = await get_db_pool()
            
            # Get episode and media information
            episode_data = await episode_queries.get_episode_by_id(episode_id, pool)
            if not episode_data:
                logger.error(f"Episode {episode_id} not found in database")
                return None
                
            media_id = episode_data.get('media_id')
            api_episode_id = episode_data.get('api_episode_id')
            
            if not media_id or not api_episode_id:
                logger.error(f"Episode {episode_id} missing media_id or api_episode_id")
                return None
                
            # Get media record to determine source API
            media_record = await media_queries.get_media_by_id_from_db(media_id)
            if not media_record:
                logger.error(f"Media {media_id} not found in database")
                return None
                
            source_api = media_record.get('source_api')
            api_id = media_record.get('api_id')
            
            if not source_api or not api_id:
                logger.error(f"Media {media_id} missing source_api or api_id")
                return None
                
            # Re-fetch episode data from source API
            episode_handler = EpisodeHandlerService()
            fresh_episodes = await episode_handler._fetch_episodes_from_source(media_record, 50)  # Get more episodes to find the right one
            
            # Find the matching episode by api_episode_id
            for fresh_episode in fresh_episodes:
                fresh_api_id = fresh_episode.get('id') if source_api == "ListenNotes" else fresh_episode.get('episode_id')
                if str(fresh_api_id) == str(api_episode_id):
                    # Extract the fresh audio URL
                    if source_api == "ListenNotes":
                        fresh_audio_url = fresh_episode.get('audio') or fresh_episode.get('enclosure_url')
                    elif source_api == "PodscanFM":
                        fresh_audio_url = fresh_episode.get('episode_audio_url')
                    else:
                        logger.error(f"Unknown source_api: {source_api}")
                        return None
                        
                    if fresh_audio_url:
                        # Update the episode record with the fresh URL
                        await episode_queries.update_episode_audio_url(episode_id, fresh_audio_url, pool)
                        logger.info(f"Refreshed audio URL for episode {episode_id}: {fresh_audio_url}")
                        return fresh_audio_url
                    else:
                        logger.warning(f"Fresh episode data for {api_episode_id} has no audio URL")
                        return None
                        
            logger.warning(f"Could not find episode {api_episode_id} in fresh data from {source_api}")
            return None
            
        except Exception as e:
            logger.error(f"Error refreshing audio URL for episode {episode_id}: {e}", exc_info=True)
            return None

    async def _upload_audio_file_to_gemini(self, file_path: str):
        """Create audio part from file for Gemini API using grpc client.

        IMPORTANT: Due to Google API v1beta breaking changes, we cannot use genai.upload_file()
        as it requires ragStoreName parameter. Instead, we read the file and create an audio Part
        directly, which works with the grpc transport.
        """
        from google.generativeai import protos

        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {file_path}")

        extension = path.suffix.lower()
        mime_map = {
            '.mp3': 'audio/mp3',
            '.wav': 'audio/wav',
            '.flac': 'audio/flac',
            '.m4a': 'audio/mp4',
            '.aac': 'audio/aac',
            '.mp4': 'audio/mp4'
        }

        # Check if we need to convert MP4 to MP3 using FFmpeg (memory-efficient)
        if extension == '.mp4':
            logger.info(f"Converting MP4 to MP3 for Gemini compatibility: {file_path}")
            try:
                # Use FFmpeg for memory-efficient conversion
                with temp_audio_file(suffix=".mp3") as temp_mp3_path:
                    import subprocess
                    cmd = [
                        FFMPEG_PATH or 'ffmpeg',
                        '-i', file_path,
                        '-acodec', 'mp3',
                        '-y',  # Overwrite output
                        temp_mp3_path
                    ]

                    result = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)

                    if result.returncode != 0:
                        logger.error(f"FFmpeg conversion failed: {result.stderr}")
                        raise ValueError(f"Failed to convert MP4 to MP3: {result.stderr}")

                    logger.info(f"Successfully converted MP4 to MP3: {temp_mp3_path}")

                    # Read the converted file and create audio part
                    with open(temp_mp3_path, 'rb') as f:
                        audio_data = f.read()

                    audio_part = protos.Part(
                        inline_data=protos.Blob(
                            mime_type='audio/mp3',
                            data=audio_data
                        )
                    )
                    logger.debug(f"Created audio part from converted MP3 ({len(audio_data)} bytes)")
                    return audio_part

            except Exception as e:
                logger.error(f"Failed to convert MP4 to MP3: {e}")
                raise ValueError(f"Failed to process MP4 file: {e}")

        # For other supported formats, read file and create audio part directly
        mime_type = mime_map.get(extension)
        if not mime_type:
            raise ValueError(f"Unsupported audio format: {extension}")

        # Read audio file data
        with open(file_path, 'rb') as f:
            audio_data = f.read()

        # Create audio part with inline data
        audio_part = protos.Part(
            inline_data=protos.Blob(
                mime_type=mime_type,
                data=audio_data
            )
        )

        logger.debug(f"Created audio part with inline data ({len(audio_data)} bytes, {mime_type})")
        return audio_part

    async def _process_audio_file_for_gemini(self, file_path: str) -> dict:
        """Legacy method kept for compatibility - redirects to upload method."""
        # This method is now deprecated but kept for backward compatibility
        # It uploads the file and returns a reference instead of base64 data
        uploaded_file = await self._upload_audio_file_to_gemini(file_path)
        return {"file": uploaded_file}

    async def _transcribe_gemini_api_call(self, audio_content, episode_name: Optional[str] = None, chunk_id: Optional[int] = None) -> str:
        if not self._model:
            raise RuntimeError("Gemini model not initialized.")

        chunk_info = f" (chunk {chunk_id})" if chunk_id is not None else ""
        prompt = "Transcribe this podcast with speaker labels and timestamps in [HH:MM:SS] format. If a speaker's name isn't mentioned, label them as 'Host', 'Guest', or 'Speaker 1', 'Speaker 2', etc."

        # Handle both old dict format and new file upload format
        if isinstance(audio_content, dict):
            if "file" in audio_content:
                # New format with uploaded file
                audio_input = audio_content["file"]
            else:
                # Legacy base64 format (shouldn't happen but kept for safety)
                audio_input = audio_content
        else:
            # Direct file object
            audio_input = audio_content

        retry_delay = self.RETRY_DELAY
        for attempt in range(self.MAX_RETRIES):
            try:
                logger.info(f"Sending transcription request{chunk_info} (attempt {attempt+1}/{self.MAX_RETRIES})...")
                async with self._gemini_api_semaphore:
                    # FIXED: Use asyncio.to_thread with sync generate_content instead of broken async version
                    # See: https://github.com/google-gemini/deprecated-generative-ai-python/issues/732
                    try:
                        response = await asyncio.wait_for(
                            asyncio.to_thread(
                                self._model.generate_content,
                                [audio_input, prompt],
                                generation_config={"temperature": 0.1}
                            ),
                            timeout=600  # 10 minute timeout for transcription
                        )
                    except asyncio.TimeoutError:
                        raise DeadlineExceeded(f"Transcription timed out after 600 seconds{chunk_info}")
                logger.info(f"Transcription complete{chunk_info}")
                return response.text
            except (ResourceExhausted, ServiceUnavailable, DeadlineExceeded, InternalServerError) as e:
                # Check if it's a retriable error
                is_retriable = True
                if isinstance(e, DeadlineExceeded) and '504' in str(e):
                    logger.warning(f"Thread cancellation error{chunk_info}: {e}")
                elif isinstance(e, ServiceUnavailable) and 'overloaded' in str(e).lower():
                    logger.warning(f"Model overloaded{chunk_info}: {e}")
                
                if attempt < self.MAX_RETRIES - 1 and is_retriable:
                    # Exponential backoff with jitter
                    jitter = random.uniform(0, retry_delay * 0.3)
                    actual_delay = retry_delay + jitter
                    
                    logger.warning(f"Retriable API error{chunk_info}: {e}. Retrying in {actual_delay:.2f} seconds...")
                    await asyncio.sleep(actual_delay)
                    retry_delay = min(retry_delay * 2, 60)  # Cap at 60 seconds
                else:
                    logger.error(f"Failed to transcribe{chunk_info} after {self.MAX_RETRIES} attempts: {e}")
                    raise
            except Exception as e:
                # Check if it's a known retriable error pattern
                error_str = str(e).lower()
                if ('503' in error_str or '504' in error_str or 'overloaded' in error_str or 
                    'timeout' in error_str or 'deadline' in error_str):
                    if attempt < self.MAX_RETRIES - 1:
                        jitter = random.uniform(0, retry_delay * 0.3)
                        actual_delay = retry_delay + jitter
                        
                        logger.warning(f"Retriable error pattern detected{chunk_info}: {e}. Retrying in {actual_delay:.2f} seconds...")
                        await asyncio.sleep(actual_delay)
                        retry_delay = min(retry_delay * 2, 60)
                        continue
                
                logger.error(f"An unexpected error occurred during Gemini API call{chunk_info}: {e}")
                raise

    # Keep old pydub method as fallback
    async def _process_audio_chunk_pydub(self, chunk_index: int, audio_segment: AudioSegment, total_chunks: int, chunk_length_ms: int, overlap_ms: int, file_suffix: str, episode_name: Optional[str]) -> tuple[int, str]:
        """Legacy pydub-based chunk processing - kept as fallback."""
        try:
            logger.info(f"Processing chunk {chunk_index+1} of {total_chunks} (pydub fallback)")
            start_ms = max(chunk_index * chunk_length_ms - overlap_ms, 0) if chunk_index > 0 else 0
            end_ms = min((chunk_index + 1) * chunk_length_ms, len(audio_segment))
            chunk = audio_segment[start_ms:end_ms]

            with temp_audio_file(suffix=file_suffix) as temp_path:
                await asyncio.to_thread(chunk.export, temp_path, format="mp3")
                # Use file upload instead of base64 encoding
                uploaded_file = await self._upload_audio_file_to_gemini(temp_path)
                chunk_transcript = await self._transcribe_gemini_api_call(uploaded_file, f"{episode_name} - Part {chunk_index+1}" if episode_name else f"Chunk {chunk_index+1}", chunk_id=chunk_index+1)
                return chunk_index, chunk_transcript
        except Exception as e:
            logger.error(f"Error processing chunk {chunk_index+1}: {e}", exc_info=True)
            return chunk_index, f"ERROR in chunk {chunk_index+1}: {str(e)}"

    async def _get_audio_duration_ffmpeg(self, file_path: str) -> float:
        """Get audio duration using FFprobe without loading file into memory."""
        import subprocess
        import json

        cmd = [
            FFPROBE_PATH or 'ffprobe',
            '-v', 'error',
            '-show_entries', 'format=duration',
            '-of', 'json',
            file_path
        ]

        result = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)

        if result.returncode != 0:
            raise ValueError(f"FFprobe failed: {result.stderr}")

        data = json.loads(result.stdout)
        duration = float(data['format']['duration'])
        return duration

    async def _process_audio_chunk_ffmpeg(self, chunk_index: int, input_file: str, start_time: float,
                                         duration: float, total_chunks: int, episode_name: Optional[str]) -> tuple[int, str]:
        """Process a single audio chunk using FFmpeg streaming (no memory loading)."""
        try:
            logger.info(f"Processing chunk {chunk_index+1} of {total_chunks} using FFmpeg")

            with temp_audio_file(suffix=".mp3") as temp_chunk_path:
                import subprocess

                # Use FFmpeg to extract the chunk without loading into memory
                cmd = [
                    FFMPEG_PATH or 'ffmpeg',
                    '-ss', str(start_time),  # Start time
                    '-i', input_file,         # Input file
                    '-t', str(duration),      # Duration
                    '-acodec', 'mp3',        # Audio codec
                    '-ac', '1',              # Mono
                    '-ar', '16000',          # Sample rate 16kHz
                    '-b:a', '64k',           # Bitrate
                    '-y',                    # Overwrite
                    temp_chunk_path
                ]

                result = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)

                if result.returncode != 0:
                    raise ValueError(f"FFmpeg chunking failed: {result.stderr}")

                # Upload the chunk directly to Gemini
                uploaded_file = await self._upload_audio_file_to_gemini(temp_chunk_path)
                chunk_transcript = await self._transcribe_gemini_api_call(
                    uploaded_file,
                    f"{episode_name} - Part {chunk_index+1}" if episode_name else f"Chunk {chunk_index+1}",
                    chunk_id=chunk_index+1
                )
                return chunk_index, chunk_transcript

        except Exception as e:
            logger.error(f"Error processing chunk {chunk_index+1}: {e}", exc_info=True)
            return chunk_index, f"ERROR in chunk {chunk_index+1}: {str(e)}"

    @memory_guard(threshold_percent=50.0, system_threshold=95.0)
    async def _process_long_audio(self, file_path: str, episode_name: Optional[str] = None) -> str:
        """Process long audio files using FFmpeg streaming to avoid memory issues."""
        logger.info(f"Processing long audio file with FFmpeg streaming: {file_path}")

        # Get duration without loading file into memory
        try:
            total_duration_seconds = await self._get_audio_duration_ffmpeg(file_path)
        except Exception as e:
            logger.warning(f"FFprobe failed, falling back to pydub for duration: {e}")
            # Fallback to pydub only for duration
            audio = await asyncio.to_thread(AudioSegment.from_file, file_path)
            total_duration_seconds = len(audio) / 1000
            del audio  # Free memory immediately
            cleanup_memory()

        chunk_duration_seconds = self.DEFAULT_CHUNK_MINUTES * 60
        overlap_seconds = self.DEFAULT_OVERLAP_SECONDS
        total_chunks = int((total_duration_seconds + chunk_duration_seconds - 1) // chunk_duration_seconds)

        logger.info(f"Audio duration: {total_duration_seconds:.1f}s, will create {total_chunks} chunks")

        # Decide whether to process chunks concurrently or sequentially based on memory
        memory_info = get_memory_info()
        use_sequential = False

        if self.MEMORY_AWARE_PROCESSING:
            use_sequential = (memory_info["system_percent"] > self.SEQUENTIAL_MEMORY_THRESHOLD or
                            memory_info["process_percent"] > 40)

        # Create chunk processing tasks
        tasks = []
        for i in range(total_chunks):
            # Calculate start time with overlap
            if i == 0:
                start_time = 0
            else:
                start_time = i * chunk_duration_seconds - overlap_seconds

            # Calculate chunk duration
            if i == total_chunks - 1:
                # Last chunk: from start_time to end of file
                chunk_duration = total_duration_seconds - start_time
            else:
                chunk_duration = chunk_duration_seconds + (overlap_seconds if i > 0 else 0)

            tasks.append((i, start_time, chunk_duration))

        if use_sequential:
            logger.info(f"Using sequential processing (system: {memory_info['system_percent']:.1f}%, process: {memory_info['process_percent']:.1f}%)")
            results = []
            for i, start_time, chunk_duration in tasks:
                result = await self._process_audio_chunk_ffmpeg(
                    i, file_path, start_time, chunk_duration, total_chunks, episode_name
                )
                results.append(result)
                cleanup_memory()
                await asyncio.sleep(0.5)  # Brief pause between chunks
        else:
            logger.info(f"Using concurrent processing (system: {memory_info['system_percent']:.1f}%, process: {memory_info['process_percent']:.1f}%)")
            chunk_tasks = [
                self._process_audio_chunk_ffmpeg(i, file_path, start_time, chunk_duration, total_chunks, episode_name)
                for i, start_time, chunk_duration in tasks
            ]
            results = await asyncio.gather(*chunk_tasks)

        results.sort(key=lambda x: x[0])
        transcripts = [transcript for _, transcript in results]

        cleanup_memory()
        return "\n\n".join(transcripts)

    async def summarize_transcript(self, transcript: str, episode_title: str = "", podcast_name: str = "", episode_summary: str = "") -> str:
        """Generate a comprehensive AI summary optimized for semantic matching and embeddings."""
        logger.info("Generating comprehensive episode summary (%d chars transcript)", len(transcript))

        # --- UPDATED FOR GEMINI 2.0 FLASH ---
        # Gemini 2.0 Flash supports 1M tokens (~4M characters)
        # We'll use a conservative 800k char limit to leave room for prompt and response
        MAX_CHARS_FOR_SUMMARY = 800000  # ~200k tokens, well within Gemini's 1M token limit
        if len(transcript) > MAX_CHARS_FOR_SUMMARY:
            logger.warning(f"Transcript exceeds maximum length ({len(transcript)} chars). Truncating to {MAX_CHARS_FOR_SUMMARY}.")
            transcript = transcript[:MAX_CHARS_FOR_SUMMARY] + "..."
        else:
            logger.info(f"Processing full transcript ({len(transcript)} chars) - within Gemini 2.0 Flash limits")
        # --- END UPDATED ---
        
        # Enhanced prompt for better semantic understanding
        prompt = f"""You are an expert podcast content analyst. Create a comprehensive summary that will be used for guest matching and semantic search.

Podcast: {podcast_name if podcast_name else "Unknown Podcast"}
Episode: {episode_title if episode_title else "Untitled Episode"}

{f"Original Summary: {episode_summary}" if episode_summary else ""}

TRANSCRIPT:
{transcript}

Create a structured summary optimized for semantic matching:

**CORE THEMES**: What are the 3-5 main topics/themes discussed?

**HOST STYLE**: How does the host conduct interviews? What's their approach and expertise?

**GUEST PROFILE**: If applicable, what's the guest's background, expertise, and unique perspectives?

**KEY INSIGHTS**: What are 4-6 actionable takeaways, insights, or memorable quotes?

**AUDIENCE VALUE**: Who would most benefit from this content? What problems does it solve?

**PROFESSIONAL FOCUS**: What business/career/industry topics are covered? Any specific expertise areas?

**CONVERSATION STYLE**: Interview format, depth level, discussion style (casual/formal/technical)?

Provide a comprehensive but concise summary (400-600 words) that captures the episode's semantic essence for matching relevant guests to similar content."""
        
        try:
            async with self._gemini_api_semaphore:
                # Use asyncio.to_thread to avoid the known bug in generate_content_async
                # See: https://github.com/google-gemini/deprecated-generative-ai-python/issues/732
                response = await asyncio.to_thread(
                    self._model.generate_content,
                    [prompt],
                    generation_config={"temperature": 0.3, "max_output_tokens": 4096}
                )
            return response.text
        except Exception as e:
            logger.error(f"Error generating comprehensive episode summary: {e}", exc_info=True)
            # Fallback to basic summary if AI fails
            return f"Episode: {episode_title}\n\nBasic content from transcript: {transcript[:800]}..."

    async def compress_audio(self, audio_path: str, target_bitrate: str = "64k") -> str:
        """Compress audio file using FFmpeg (memory-efficient streaming).

        Args:
            audio_path: Path to the original audio file
            target_bitrate: Target bitrate for compression (default: 64k for mono)

        Returns:
            Path to compressed audio file
        """
        try:
            logger.info(f"Starting audio compression with FFmpeg for {audio_path}")

            # Get original file size
            original_size = os.path.getsize(audio_path) / (1024 * 1024)  # MB
            logger.info(f"Original size: {original_size:.1f}MB")

            # Create compressed file path
            compressed_path = audio_path.replace('.mp3', '_compressed.mp3').replace('.mp4', '_compressed.mp3')
            if compressed_path == audio_path:
                compressed_path = audio_path + '_compressed.mp3'

            # Use FFmpeg for memory-efficient compression
            import subprocess
            cmd = [
                FFMPEG_PATH or 'ffmpeg',
                '-i', audio_path,        # Input file
                '-acodec', 'mp3',        # Audio codec
                '-ac', '1',              # Convert to mono
                '-ar', '16000',          # Sample rate 16kHz
                '-b:a', target_bitrate,  # Bitrate
                '-y',                    # Overwrite output
                compressed_path
            ]

            logger.info(f"Compressing to {compressed_path} with bitrate {target_bitrate}...")
            result = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)

            if result.returncode != 0:
                logger.error(f"FFmpeg compression failed: {result.stderr}")
                # Return original path if compression fails
                return audio_path

            # Check compressed size
            compressed_size = os.path.getsize(compressed_path) / (1024 * 1024)  # MB
            compression_ratio = (1 - compressed_size / original_size) * 100

            logger.info(f"Compression complete: {compressed_size:.1f}MB "
                       f"({compression_ratio:.1f}% reduction)")

            # Clean up original file to save space
            try:
                os.remove(audio_path)
                logger.info(f"Removed original file: {audio_path}")
            except Exception as e:
                logger.warning(f"Could not remove original file {audio_path}: {e}")

            return compressed_path

        except Exception as e:
            logger.error(f"Error compressing audio {audio_path}: {e}")
            # Return original path if compression fails
            return audio_path

    async def transcribe_audio(self, audio_path: str, episode_id: int, episode_title: Optional[str] = None) -> Tuple[str, Optional[str], Optional[List[float]]]:
        # Use global semaphore to limit total concurrent transcriptions
        async with GLOBAL_TRANSCRIPTION_SEMAPHORE:
            if not os.path.exists(audio_path):
                raise FileNotFoundError(f"Audio file not found at: {audio_path}")

            # Check file size before processing
            file_size = os.path.getsize(audio_path)
            if file_size < 1024:  # Less than 1KB
                raise ValueError(f"Audio file too small ({file_size} bytes), likely corrupted: {audio_path}")

            # NOTE: Size limit checking now happens during download (in _download_audio_sync)
            # Files >2000MB are rejected before download
            # Files 500-2000MB are downloaded and compressed before reaching here

            transcript, summary, embedding = "", None, None
            should_cleanup = False  # Flag to determine if we should clean up the input file
            
            try:
                # Check if this is a temp file we should clean up (if it's in temp directory)
                temp_dir = tempfile.gettempdir()
                if audio_path.startswith(temp_dir):
                    should_cleanup = True
                    logger.debug(f"Audio file {audio_path} is in temp directory, will clean up after processing")
            
                # Get duration without loading entire file into memory
                try:
                    duration_seconds = await self._get_audio_duration_ffmpeg(audio_path)
                    duration_minutes = duration_seconds / 60
                except Exception as e:
                    logger.warning(f"FFprobe failed, using pydub for duration: {e}")
                    # Fallback to pydub only if FFprobe fails
                    audio = await asyncio.to_thread(AudioSegment.from_file, audio_path)
                    duration_minutes = len(audio) / (60 * 1000)
                    del audio  # Free memory immediately
                    cleanup_memory()

                if duration_minutes > self.MAX_SINGLE_CHUNK_DURATION_MINUTES:
                    transcript = await self._process_long_audio(audio_path, episode_name=episode_title)
                else:
                    # Use file upload instead of base64 encoding
                    uploaded_file = await self._upload_audio_file_to_gemini(audio_path)
                    transcript = await self._transcribe_gemini_api_call(uploaded_file, episode_title)

                if transcript and "ERROR in chunk" not in transcript:
                    # Create enhanced summary with context
                    summary = await self.summarize_transcript(
                        transcript=transcript,
                        episode_title=episode_title or "Untitled Episode",
                        podcast_name="",  # Could be passed as parameter if needed
                        episode_summary=""  # Could include original Podscan summary if available
                    )
                    # Use only title + AI summary for embeddings (no transcript truncation)
                    embedding_text = f"Title: {episode_title or 'Untitled Episode'}\nSummary: {summary}"
                    embedding = await self._openai_service.get_embedding(text=embedding_text, workflow="episode_embedding", related_ids={"episode_id": episode_id})
            except Exception as e:
                logger.error(f"Error during transcription process for {audio_path}: {e}", exc_info=True)
                raise
            finally:
                # Clean up the audio file if it's a temp file
                if should_cleanup and os.path.exists(audio_path):
                    try:
                        os.remove(audio_path)
                        logger.debug(f"Cleaned up temp audio file: {audio_path}")
                    except Exception as e:
                        logger.error(f"Failed to clean up temp audio file {audio_path}: {e}")
            
            return transcript, summary, embedding