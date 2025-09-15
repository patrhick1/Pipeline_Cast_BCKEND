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
GLOBAL_TRANSCRIPTION_SEMAPHORE = asyncio.Semaphore(int(os.getenv("GLOBAL_TRANSCRIPTION_LIMIT", "3")))
DOWNLOAD_SEMAPHORE = asyncio.Semaphore(int(os.getenv("MAX_CONCURRENT_DOWNLOADS", "1")))

# --- Global FFmpeg/FFprobe Configuration ---
# Hardcode the path for ffmpeg and ffprobe inside the Docker container
# This is a more robust solution than relying on environment variables in this case.
ffmpeg_path = "/usr/bin/ffmpeg"
ffprobe_path = "/usr/bin/ffprobe"

if os.path.exists(ffmpeg_path):
    AudioSegment.converter = ffmpeg_path
    logger.info(f"Hardcoded ffmpeg path to: {ffmpeg_path}")
else:
    logger.error(f"FATAL: ffmpeg executable not found at hardcoded path: {ffmpeg_path}")

if os.path.exists(ffprobe_path):
    pydub.utils.get_prober_name = lambda: ffprobe_path
    logger.info(f"Hardcoded ffprobe path to: {ffprobe_path}")
else:
    logger.error(f"FATAL: ffprobe executable not found at hardcoded path: {ffprobe_path}")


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
    MAX_CHUNK_CONCURRENCY = int(os.getenv("CHUNK_CONCURRENCY", "3"))  # Reduced from 10 to 3
    MAX_SINGLE_CHUNK_DURATION_MINUTES = 59 # Gemini 2.5 has a 1-hour limit per file
    DEFAULT_CHUNK_MINUTES = 45
    DEFAULT_OVERLAP_SECONDS = 30
    MAX_TRANSCRIPT_CHARS_FOR_EMBEDDING = 10000
    MEMORY_AWARE_PROCESSING = os.getenv("MEMORY_AWARE_PROCESSING", "true").lower() == "true"
    SEQUENTIAL_MEMORY_THRESHOLD = float(os.getenv("SEQUENTIAL_MEMORY_THRESHOLD", "65.0"))  # Lowered to trigger sequential processing earlier

    def __init__(self, api_key: Optional[str] = None):
        self._model: Optional[genai.GenerativeModel] = None
        self._api_key = api_key or os.getenv("GEMINI_API_KEY")
        if not self._api_key:
            raise ValueError("GEMINI_API_KEY is required.")
        
        self._openai_service = OpenAIService()
        self._gemini_api_semaphore = asyncio.Semaphore(int(os.getenv("GEMINI_API_CONCURRENCY", "3")))  # Reduced from 10 to 3
        self._setup_gemini_api()
        logger.info("MediaTranscriber initialized.")

    def _setup_gemini_api(self):
        genai.configure(api_key=self._api_key)
        self._model = genai.GenerativeModel('gemini-2.5-flash')
        logger.info("Gemini API configured for MediaTranscriber.")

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
        """
        parsed_url = urlparse(url)
        file_extension = os.path.splitext(parsed_url.path)[1] or ".mp3"
        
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
                MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "500"))
                COMPRESS_THRESHOLD_MB = int(os.getenv("COMPRESS_THRESHOLD_MB", "500"))
                MAX_DOWNLOAD_SIZE_MB = int(os.getenv("MAX_DOWNLOAD_SIZE_MB", "2000"))  # 2GB absolute max
                
                if file_size_mb > MAX_DOWNLOAD_SIZE_MB:
                    # File is too large even for compression
                    error_msg = f"File too large even for compression: {file_size_mb:.1f} MB (max: {MAX_DOWNLOAD_SIZE_MB} MB)"
                    logger.error(f"Error downloading audio from {url}: {error_msg}")
                    raise ValueError(error_msg)
                
                if file_size_mb > COMPRESS_THRESHOLD_MB:
                    # File will need compression after download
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

    async def _process_audio_file_for_gemini(self, file_path: str) -> dict:
        return await asyncio.to_thread(self.__sync_process_audio_file_for_gemini, file_path)

    def __sync_process_audio_file_for_gemini(self, file_path: str) -> dict:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {file_path}")
        
        extension = path.suffix.lower()
        mime_map = {'.mp3': 'audio/mp3', '.wav': 'audio/wav', '.flac': 'audio/flac', '.m4a': 'audio/mp4', '.aac': 'audio/aac'}
        
        # Check if we need to convert MP4 to MP3
        if extension == '.mp4':
            logger.info(f"Converting MP4 to MP3 for Gemini compatibility: {file_path}")
            try:
                # Load the MP4 file using pydub
                audio = AudioSegment.from_file(file_path, format="mp4")
                
                # Create a temporary MP3 file
                with temp_audio_file(suffix=".mp3") as temp_mp3_path:
                    # Export as MP3
                    audio.export(temp_mp3_path, format="mp3")
                    logger.info(f"Successfully converted MP4 to MP3: {temp_mp3_path}")
                    
                    # Process the converted MP3 file
                    with open(temp_mp3_path, 'rb') as f:
                        audio_data = f.read()
                    
                    return {"mime_type": "audio/mp3", "data": base64.b64encode(audio_data).decode('utf-8')}
                    
            except Exception as e:
                logger.error(f"Failed to convert MP4 to MP3: {e}")
                raise ValueError(f"Failed to process MP4 file: {e}")
        
        # For other supported formats, process normally
        mime_type = mime_map.get(extension)
        if not mime_type:
            raise ValueError(f"Unsupported audio format: {extension}")
        
        with open(file_path, 'rb') as f:
            audio_data = f.read()
        
        return {"mime_type": mime_type, "data": base64.b64encode(audio_data).decode('utf-8')}

    async def _transcribe_gemini_api_call(self, audio_content: dict, episode_name: Optional[str] = None, chunk_id: Optional[int] = None) -> str:
        if not self._model:
            raise RuntimeError("Gemini model not initialized.")
        
        chunk_info = f" (chunk {chunk_id})" if chunk_id is not None else ""
        prompt = "Transcribe this podcast with speaker labels and timestamps in [HH:MM:SS] format. If a speaker's name isn't mentioned, label them as 'Host', 'Guest', or 'Speaker 1', 'Speaker 2', etc."
        
        retry_delay = self.RETRY_DELAY
        for attempt in range(self.MAX_RETRIES):
            try:
                logger.info(f"Sending transcription request{chunk_info} (attempt {attempt+1}/{self.MAX_RETRIES})...")
                async with self._gemini_api_semaphore:
                    # Apply timeout using asyncio.wait_for
                    try:
                        response = await asyncio.wait_for(
                            self._model.generate_content_async(
                                [audio_content, prompt], 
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

    async def _process_audio_chunk(self, chunk_index: int, audio_segment: AudioSegment, total_chunks: int, chunk_length_ms: int, overlap_ms: int, file_suffix: str, episode_name: Optional[str]) -> tuple[int, str]:
        try:
            logger.info(f"Processing chunk {chunk_index+1} of {total_chunks}")
            start_ms = max(chunk_index * chunk_length_ms - overlap_ms, 0) if chunk_index > 0 else 0
            end_ms = min((chunk_index + 1) * chunk_length_ms, len(audio_segment))
            chunk = audio_segment[start_ms:end_ms]
            
            with temp_audio_file(suffix=file_suffix) as temp_path:
                await asyncio.to_thread(chunk.export, temp_path, format="mp3")
                audio_content = await self._process_audio_file_for_gemini(temp_path)
                chunk_transcript = await self._transcribe_gemini_api_call(audio_content, f"{episode_name} - Part {chunk_index+1}" if episode_name else f"Chunk {chunk_index+1}", chunk_id=chunk_index+1)
                return chunk_index, chunk_transcript
        except Exception as e:
            logger.error(f"Error processing chunk {chunk_index+1}: {e}", exc_info=True)
            return chunk_index, f"ERROR in chunk {chunk_index+1}: {str(e)}"

    @memory_guard(threshold_percent=50.0, system_threshold=95.0)
    async def _process_long_audio(self, file_path: str, episode_name: Optional[str] = None) -> str:
        logger.info(f"Processing long audio file: {file_path}")
        
        # Force garbage collection before processing to free up memory
        cleanup_memory()
        
        # Log current memory status
        memory_info = get_memory_info()
        logger.info(f"Memory before processing: System {memory_info['system_percent']:.1f}%, Process {memory_info['process_percent']:.1f}%")
        
        audio = await asyncio.to_thread(AudioSegment.from_file, file_path)
        chunk_length_ms = self.DEFAULT_CHUNK_MINUTES * 60 * 1000
        overlap_ms = self.DEFAULT_OVERLAP_SECONDS * 1000
        total_chunks = -(-len(audio) // chunk_length_ms) # Ceiling division
        
        # Decide whether to process chunks concurrently or sequentially based on memory
        memory_info = get_memory_info()
        use_sequential = False
        
        if self.MEMORY_AWARE_PROCESSING:
            use_sequential = (memory_info["system_percent"] > self.SEQUENTIAL_MEMORY_THRESHOLD or 
                            memory_info["process_percent"] > 40)
        
        if use_sequential:
            logger.info(f"Using sequential processing due to memory constraints (system: {memory_info['system_percent']:.1f}%, process: {memory_info['process_percent']:.1f}%)")
            results = []
            for i in range(total_chunks):
                result = await self._process_audio_chunk(i, audio, total_chunks, chunk_length_ms, overlap_ms, Path(file_path).suffix, episode_name)
                results.append(result)
                # Clean up after each chunk in sequential mode
                cleanup_memory()
                await asyncio.sleep(0.5)  # Brief pause between chunks
        else:
            logger.info(f"Using concurrent processing (system: {memory_info['system_percent']:.1f}%, process: {memory_info['process_percent']:.1f}%)")
            tasks = [
                self._process_audio_chunk(i, audio, total_chunks, chunk_length_ms, overlap_ms, Path(file_path).suffix, episode_name)
                for i in range(total_chunks)
            ]
            results = await asyncio.gather(*tasks)
        
        results.sort(key=lambda x: x[0])
        transcripts = [transcript for _, transcript in results]
        
        # Free memory after processing chunks
        del audio
        cleanup_memory()
        
        return "\n\n".join(transcripts)

    async def summarize_transcript(self, transcript: str, episode_title: str = "", podcast_name: str = "", episode_summary: str = "") -> str:
        """Generate a comprehensive AI summary optimized for semantic matching and embeddings."""
        logger.info("Generating comprehensive episode summary (%d chars transcript)", len(transcript))
        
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
                response = await self._model.generate_content_async(
                    [prompt],
                    generation_config={"temperature": 0.3, "max_output_tokens": 2048}
                )

            # Check if response was blocked by safety filters
            if not response.parts or not response.text:
                # Check finish reason (2 = safety filter blocked)
                if response.candidates and response.candidates[0].finish_reason == 2:
                    logger.warning(f"Gemini safety filter blocked content for episode: {episode_title}")
                    # Return a safe fallback summary
                    return f"Episode: {episode_title}\n\nThis episode discusses professional topics that triggered content moderation. The transcript contains valuable business insights but could not be fully summarized due to safety filters.\n\nKey topics from transcript: {transcript[:500]}..."
                else:
                    logger.warning(f"Empty response from Gemini for episode: {episode_title}")
                    return f"Episode: {episode_title}\n\nSummary unavailable. Transcript excerpt: {transcript[:800]}..."

            return response.text
        except ValueError as e:
            # Handle the specific "response.text" error
            if "finish_reason" in str(e) and "is 2" in str(e):
                logger.warning(f"Gemini safety filter blocked content for episode: {episode_title}")
                return f"Episode: {episode_title}\n\nThis episode contains content that was flagged by automated safety filters. The discussion covers professional topics that may include sensitive business scenarios.\n\nTranscript excerpt: {transcript[:500]}..."
        except Exception as e:
            logger.error(f"Error generating comprehensive episode summary: {e}", exc_info=True)
            # Fallback to basic summary if AI fails
            return f"Episode: {episode_title}\n\nBasic content from transcript: {transcript[:800]}..."

    def compress_audio(self, audio_path: str, target_bitrate: str = "64k") -> str:
        """Compress audio file to reduce size for processing.
        
        Args:
            audio_path: Path to the original audio file
            target_bitrate: Target bitrate for compression (default: 64k for mono)
        
        Returns:
            Path to compressed audio file
        """
        try:
            logger.info(f"Starting audio compression for {audio_path}")
            
            # Load the audio file
            try:
                logger.info(f"[Compression] Loading audio file into pydub: {audio_path}")
                audio = AudioSegment.from_file(audio_path)
                logger.info(f"[Compression] Successfully loaded audio file.")
            except Exception as pydub_error:
                logger.error(f"[Compression] Pydub/FFMPEG failed to load audio file {audio_path}. Error: {pydub_error}", exc_info=True)
                raise pydub_error
            
            # Get original file info
            original_size = os.path.getsize(audio_path) / (1024 * 1024)  # MB
            original_duration = len(audio) / 1000  # seconds
            original_channels = audio.channels
            original_frame_rate = audio.frame_rate
            
            logger.info(f"Original: {original_size:.1f}MB, {original_duration:.1f}s, "
                       f"{original_channels} channels, {original_frame_rate}Hz")
            
            # Convert to mono to reduce size
            if audio.channels > 1:
                logger.info("Converting to mono...")
                audio = audio.set_channels(1)
            
            # Reduce sample rate if it's very high
            if audio.frame_rate > 16000:
                logger.info(f"Reducing sample rate from {audio.frame_rate} to 16000Hz...")
                audio = audio.set_frame_rate(16000)
            
            # Create compressed file path
            compressed_path = audio_path.replace('.mp3', '_compressed.mp3').replace('.mp4', '_compressed.mp3')
            if compressed_path == audio_path:
                compressed_path = audio_path + '_compressed.mp3'
            
            # Export with compression
            logger.info(f"Exporting compressed audio to {compressed_path} with bitrate {target_bitrate}...")
            audio.export(
                compressed_path,
                format="mp3",
                bitrate=target_bitrate,
                parameters=["-ac", "1"]  # Force mono
            )
            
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
            
            # Skip extremely large files (> 500MB)
            MAX_FILE_SIZE = 500 * 1024 * 1024  # 500MB
            if file_size > MAX_FILE_SIZE:
                raise ValueError(f"Audio file too large ({file_size / (1024*1024):.1f} MB), skipping to avoid timeout: {audio_path}")

            transcript, summary, embedding = "", None, None
            should_cleanup = False  # Flag to determine if we should clean up the input file
            
            try:
                # Check if this is a temp file we should clean up (if it's in temp directory)
                temp_dir = tempfile.gettempdir()
                if audio_path.startswith(temp_dir):
                    should_cleanup = True
                    logger.debug(f"Audio file {audio_path} is in temp directory, will clean up after processing")
            
                try:
                    logger.info(f"Loading audio file into pydub: {audio_path}")
                    audio = await asyncio.to_thread(AudioSegment.from_file, audio_path)
                    duration_minutes = len(audio) / (60 * 1000)
                    logger.info(f"Successfully loaded audio file. Detected duration: {duration_minutes:.2f} minutes.")
                except Exception as pydub_error:
                    logger.error(f"Pydub/FFMPEG failed to load audio file {audio_path}. Error: {pydub_error}", exc_info=True)
                    # Re-raise the exception to be handled by the main retry loop
                    raise pydub_error
                
                if duration_minutes > self.MAX_SINGLE_CHUNK_DURATION_MINUTES:
                    transcript = await self._process_long_audio(audio_path, episode_name=episode_title)
                else:
                    audio_content = await self._process_audio_file_for_gemini(audio_path)
                    transcript = await self._transcribe_gemini_api_call(audio_content, episode_title)

                if transcript and "ERROR in chunk" not in transcript:
                    # Create enhanced summary with context
                    summary = await self.summarize_transcript(
                        transcript=transcript,
                        episode_title=episode_title or "Untitled Episode",
                        podcast_name="",  # Could be passed as parameter if needed
                        episode_summary=""  # Could include original Podscan summary if available
                    )
                    # Use only title + AI summary for embeddings
                    embedding_text = f"Title: {episode_title or 'Untitled Episode'}\nSummary: {summary}"
                    
                    # Truncate embedding_text to fit within the model's context window
                    # text-embedding-ada-002 has a limit of 8191 tokens. We use a safe character limit.
                    MAX_EMBEDDING_CHARS = 30000 
                    if len(embedding_text) > MAX_EMBEDDING_CHARS:
                        logger.warning(f"Truncating embedding text for episode {episode_id} from {len(embedding_text)} to {MAX_EMBEDDING_CHARS} characters.")
                        embedding_text = embedding_text[:MAX_EMBEDDING_CHARS]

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