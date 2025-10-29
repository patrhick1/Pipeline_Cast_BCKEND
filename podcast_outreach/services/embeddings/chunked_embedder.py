"""
Service for creating and managing chunked embeddings for episodes.
Uses LangChain's advanced chunking strategies to preserve semantic coherence.
"""

import logging
from typing import List, Dict, Any, Optional, Tuple
import tiktoken
import asyncio
from datetime import datetime

# LangChain imports for better chunking
from langchain.text_splitter import (
    RecursiveCharacterTextSplitter,
    TokenTextSplitter,
    SentenceTransformersTokenTextSplitter
)
from langchain_experimental.text_splitter import SemanticChunker
from langchain_openai import OpenAIEmbeddings

from podcast_outreach.database.connection import get_db_pool
from podcast_outreach.services.ai.openai_client import OpenAIService
from podcast_outreach.database.queries import episodes as episode_queries
from podcast_outreach.config import OPENAI_API_KEY

logger = logging.getLogger(__name__)

class ChunkedEmbeddingService:
    """
    Service to create and manage chunked embeddings for episode content.
    Uses LangChain's advanced chunking strategies for semantic coherence.
    """

    # Optimal chunk size for embeddings (in tokens)
    # text-embedding-3-small has a max of 8191 tokens, but smaller chunks often work better for retrieval
    # Reduced chunk size to ensure proper splitting of episodes
    DEFAULT_CHUNK_SIZE = 800  # Tokens per chunk (approx 3200 chars)
    DEFAULT_CHUNK_OVERLAP = 100  # Overlap between chunks for context preservation
    MAX_CHUNK_SIZE = 1000  # Maximum tokens per chunk

    def __init__(self, chunking_strategy: str = "recursive"):
        """
        Initialize the service with specified chunking strategy.

        Args:
            chunking_strategy: One of "recursive", "semantic", or "token"
        """
        self.openai_service = OpenAIService()
        self.tokenizer = tiktoken.encoding_for_model("text-embedding-3-small")
        self.chunking_strategy = chunking_strategy

        # Initialize the appropriate text splitter
        if chunking_strategy == "semantic":
            # Semantic chunker groups text by meaning
            self.embeddings = OpenAIEmbeddings(
                openai_api_key=OPENAI_API_KEY,
                model="text-embedding-3-small"
            )
            self.text_splitter = SemanticChunker(
                self.embeddings,
                breakpoint_threshold_type="percentile",  # or "standard_deviation", "interquartile"
                breakpoint_threshold_amount=70  # Percentile for semantic similarity
            )
        elif chunking_strategy == "token":
            # Token-based splitting with exact token counts
            self.text_splitter = TokenTextSplitter(
                chunk_size=self.DEFAULT_CHUNK_SIZE,
                chunk_overlap=self.DEFAULT_CHUNK_OVERLAP,
                model_name="gpt-3.5-turbo"  # Uses cl100k_base encoding
            )
        else:  # Default to recursive
            # RecursiveCharacterTextSplitter - best general purpose splitter
            # Tries to split on paragraphs, then sentences, then words
            self.text_splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.DEFAULT_CHUNK_SIZE,  # Use token count directly
                chunk_overlap=self.DEFAULT_CHUNK_OVERLAP,
                length_function=self._count_tokens,  # Use token counting
                separators=[
                    "\n\n",    # Double newline (paragraphs)
                    "\n",      # Single newline
                    ". ",      # Sentences
                    "! ",      # Exclamations
                    "? ",      # Questions
                    "; ",      # Semicolons
                    ", ",      # Commas
                    " ",       # Spaces
                    ""         # Characters
                ],
                is_separator_regex=False
            )

        logger.info(f"ChunkedEmbeddingService initialized with {chunking_strategy} strategy")

    def _count_tokens(self, text: str) -> int:
        """Count tokens in text using tiktoken."""
        return len(self.tokenizer.encode(text))

    def _chunk_text(self, text: str) -> List[Dict[str, Any]]:
        """
        Chunk text using the configured LangChain text splitter.

        Args:
            text: The text to chunk

        Returns:
            List of chunk dictionaries with text and metadata
        """
        # Clean and prepare text
        text = text.strip()
        if not text:
            return []

        # Use LangChain's splitter to create chunks
        if self.chunking_strategy == "semantic":
            # Semantic chunker returns documents
            documents = self.text_splitter.create_documents([text])
            text_chunks = [doc.page_content for doc in documents]
        else:
            # Other splitters return text chunks directly
            text_chunks = self.text_splitter.split_text(text)

        # Convert to our format with metadata
        chunks = []
        for i, chunk_text in enumerate(text_chunks):
            chunks.append({
                'chunk_index': i,
                'text': chunk_text,
                'tokens': self._count_tokens(chunk_text)
            })

        logger.info(f"Created {len(chunks)} chunks using {self.chunking_strategy} strategy")
        return chunks

    def create_documents_with_metadata(
        self,
        text: str,
        metadata: Dict[str, Any] = None
    ) -> List[Dict[str, Any]]:
        """
        Create document chunks with metadata for better retrieval.

        Args:
            text: The text to chunk
            metadata: Additional metadata to include with each chunk

        Returns:
            List of documents with text and metadata
        """
        chunks = self._chunk_text(text)

        # Add metadata to each chunk
        for chunk in chunks:
            if metadata:
                chunk['metadata'] = {
                    **metadata,
                    'chunk_index': chunk['chunk_index'],
                    'chunk_tokens': chunk['tokens']
                }

        return chunks

    async def create_episode_embeddings(
        self,
        episode_id: int,
        force_recreate: bool = False
    ) -> Dict[str, Any]:
        """
        Create chunked embeddings for an episode.

        Args:
            episode_id: The episode to create embeddings for
            force_recreate: Whether to recreate even if embeddings exist

        Returns:
            Dictionary with results
        """
        result = {
            'episode_id': episode_id,
            'success': False,
            'chunks_created': 0,
            'total_tokens': 0,
            'error': None
        }

        try:
            # Get episode data
            episode = await episode_queries.get_episode_by_id(episode_id)
            if not episode:
                result['error'] = f"Episode {episode_id} not found"
                return result

            # Check if embeddings already exist
            pool = await get_db_pool()
            async with pool.acquire() as conn:
                if not force_recreate:
                    existing = await conn.fetchval("""
                        SELECT COUNT(*) FROM episode_embeddings
                        WHERE episode_id = $1
                    """, episode_id)

                    if existing > 0:
                        # Sync the has_chunked_embeddings flag to prevent re-selection
                        await conn.execute("""
                            UPDATE episodes
                            SET
                                has_chunked_embeddings = TRUE,
                                embedding_chunks_count = $2,
                                embedding_last_updated = CURRENT_TIMESTAMP
                            WHERE episode_id = $1
                                AND has_chunked_embeddings = FALSE
                        """, episode_id, existing)

                        logger.info(f"Episode {episode_id} already has {existing} embedding chunks (flag synced)")
                        result['error'] = f"Episode {episode_id} already has {existing} embedding chunks"
                        result['chunks_created'] = existing
                        result['success'] = True  # Mark as success since embeddings exist
                        return result

                # Prepare content for embedding - USE ONLY AI SUMMARY
                title = episode.get('title', 'Untitled Episode')
                ai_summary = episode.get('ai_episode_summary')

                # MUST have AI summary for quality embeddings
                if not ai_summary:
                    result['error'] = f"Episode {episode_id} has no AI summary. Generate AI summary first before embeddings."
                    return result

                # Use ONLY title + AI summary (AI summary already contains all key info from transcript)
                full_content = f"Episode Title: {title}\n\nSummary: {ai_summary}"

                # Chunk the content using LangChain
                chunks = self._chunk_text(full_content)

                if not chunks:
                    result['error'] = "No content to create embeddings from"
                    return result

                logger.info(f"Created {len(chunks)} chunks for episode {episode_id}")

                # Delete existing embeddings if force_recreate
                if force_recreate:
                    await conn.execute("""
                        DELETE FROM episode_embeddings
                        WHERE episode_id = $1
                    """, episode_id)

                # Create embeddings for each chunk
                for chunk in chunks:
                    try:
                        # Generate embedding
                        embedding = await self.openai_service.get_embedding(
                            text=chunk['text'],
                            workflow="episode_chunk_embedding",
                            related_ids={"episode_id": episode_id, "chunk_index": chunk['chunk_index']}
                        )

                        if embedding:
                            # Convert embedding to PostgreSQL vector format
                            if isinstance(embedding, (list, tuple)):
                                embedding_str = '[' + ','.join(map(str, embedding)) + ']'
                            else:
                                embedding_str = str(embedding)

                            # Store in database - cast embedding to vector type
                            await conn.execute("""
                                INSERT INTO episode_embeddings (
                                    episode_id,
                                    chunk_index,
                                    chunk_text,
                                    chunk_tokens,
                                    embedding,
                                    embedding_model
                                ) VALUES ($1, $2, $3, $4, $5::vector, $6)
                                ON CONFLICT (episode_id, chunk_index)
                                DO UPDATE SET
                                    chunk_text = EXCLUDED.chunk_text,
                                    chunk_tokens = EXCLUDED.chunk_tokens,
                                    embedding = EXCLUDED.embedding,
                                    updated_at = CURRENT_TIMESTAMP
                            """,
                            episode_id,
                            chunk['chunk_index'],
                            chunk['text'],  # Store full chunk text - no truncation
                            chunk['tokens'],
                            embedding_str,  # Use the formatted string
                            'text-embedding-3-small'
                            )

                            result['chunks_created'] += 1
                            result['total_tokens'] += chunk['tokens']

                        # Small delay between API calls
                        await asyncio.sleep(0.1)

                    except Exception as e:
                        logger.error(f"Error creating embedding for chunk {chunk['chunk_index']}: {e}")
                        continue

                # Update episode status
                await conn.execute("""
                    UPDATE episodes
                    SET
                        has_chunked_embeddings = TRUE,
                        embedding_chunks_count = $2,
                        embedding_last_updated = CURRENT_TIMESTAMP
                    WHERE episode_id = $1
                """, episode_id, result['chunks_created'])

                result['success'] = result['chunks_created'] > 0

                logger.info(f"Successfully created {result['chunks_created']} embeddings for episode {episode_id}")

        except Exception as e:
            logger.error(f"Error creating embeddings for episode {episode_id}: {e}")
            result['error'] = str(e)

        return result

    async def search_episode_chunks(
        self,
        query_embedding: List[float],
        media_id: Optional[int] = None,
        limit: int = 10,
        min_similarity: float = 0.7
    ) -> List[Dict[str, Any]]:
        """
        Search for relevant episode chunks using vector similarity.

        Args:
            query_embedding: The embedding to search with
            media_id: Optional media ID to filter by
            limit: Maximum number of results
            min_similarity: Minimum similarity score (0-1)

        Returns:
            List of matching chunks with metadata
        """
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Build query based on whether media_id is provided
            if media_id:
                query = """
                    SELECT
                        ee.episode_id,
                        ee.chunk_index,
                        ee.chunk_text,
                        e.title as episode_title,
                        e.media_id,
                        1 - (ee.embedding <=> $1::vector) as similarity
                    FROM episode_embeddings ee
                    JOIN episodes e ON ee.episode_id = e.episode_id
                    WHERE e.media_id = $2
                        AND 1 - (ee.embedding <=> $1::vector) > $3
                    ORDER BY similarity DESC
                    LIMIT $4
                """
                results = await conn.fetch(query, query_embedding, media_id, min_similarity, limit)
            else:
                query = """
                    SELECT
                        ee.episode_id,
                        ee.chunk_index,
                        ee.chunk_text,
                        e.title as episode_title,
                        e.media_id,
                        1 - (ee.embedding <=> $1::vector) as similarity
                    FROM episode_embeddings ee
                    JOIN episodes e ON ee.episode_id = e.episode_id
                    WHERE 1 - (ee.embedding <=> $1::vector) > $2
                    ORDER BY similarity DESC
                    LIMIT $3
                """
                results = await conn.fetch(query, query_embedding, min_similarity, limit)

            return [dict(row) for row in results]

    async def get_best_episode_for_campaign(
        self,
        campaign_embedding: List[float],
        media_id: int
    ) -> Optional[int]:
        """
        Find the best matching episode for a campaign using chunked embeddings.
        Returns the episode with the highest average similarity across its chunks.
        """
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            # Get average similarity per episode
            result = await conn.fetchrow("""
                WITH episode_similarities AS (
                    SELECT
                        ee.episode_id,
                        AVG(1 - (ee.embedding <=> $1::vector)) as avg_similarity,
                        MAX(1 - (ee.embedding <=> $1::vector)) as max_similarity
                    FROM episode_embeddings ee
                    JOIN episodes e ON ee.episode_id = e.episode_id
                    WHERE e.media_id = $2
                    GROUP BY ee.episode_id
                )
                SELECT
                    episode_id,
                    avg_similarity,
                    max_similarity
                FROM episode_similarities
                ORDER BY avg_similarity DESC
                LIMIT 1
            """, campaign_embedding, media_id)

            if result:
                logger.info(f"Best episode {result['episode_id']} for media {media_id} "
                          f"with avg similarity {result['avg_similarity']:.3f}")
                return result['episode_id']

            return None


# Singleton instance
_chunked_embedder = None

def get_chunked_embedder() -> ChunkedEmbeddingService:
    """Get or create singleton instance of ChunkedEmbeddingService."""
    global _chunked_embedder
    if _chunked_embedder is None:
        _chunked_embedder = ChunkedEmbeddingService()
    return _chunked_embedder