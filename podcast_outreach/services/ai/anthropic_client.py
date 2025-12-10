# podcast_outreach/services/ai/anthropic_client.py

import os
import time
import asyncio
import uuid
from anthropic import Anthropic, AsyncAnthropic
from dotenv import load_dotenv
import logging
from typing import Optional, Any

# Import our AI usage tracker (UPDATED IMPORT)
from podcast_outreach.services.ai.tracker import tracker as ai_tracker

#Load environment variables
load_dotenv()

# fetch API Key
ANTHROPIC_API_KEY = os.getenv('ANTHROPIC_API')

# Set up logging
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s - %(levelname)s - %(message)s")


class AnthropicService:

    def __init__(self):
        self.client = AsyncAnthropic(api_key=ANTHROPIC_API_KEY)

    async def create_message(self, prompt, model='claude-3-haiku-20240307',
                       workflow="unknown", podcast_id: Optional[str] = None,
                       related_pitch_gen_id: Optional[int] = None,
                       related_campaign_id: Optional[uuid.UUID] = None, 
                       related_media_id: Optional[int] = None,
                       max_retries=3, initial_retry_delay=2):
        """
        Generate a response from Claude based on the provided prompt.
        
        Args:
            prompt (str): The text prompt to send to the Claude API
            model (str): The Claude model to use
            workflow (str): The name of the workflow using this method
            podcast_id (str, optional): Airtable record ID for tracking purposes
            max_retries (int): Maximum number of retry attempts
            initial_retry_delay (int): Initial delay in seconds before first retry (doubles with each retry)
            
        Returns:
            str: The text response from Claude
        """
        retry_count = 0
        retry_delay = initial_retry_delay
        last_exception = None
        
        while retry_count <= max_retries:
            try:
                # Start timing the execution
                start_time = time.time()
                
                # Call the Claude API
                response = await self.client.messages.create(model=model,
                                                   max_tokens=4096,
                                                   messages=[{
                                                       'role': 'user',
                                                       'content': f'{prompt}'
                                                   }],
                                                   temperature=0.1)
                
                # Calculate execution time
                execution_time = time.time() - start_time
                
                # Extract the text content to return
                content_text = response.content[0].text if response.content else "No response received."
                
                # Track token usage
                tokens_in = response.usage.input_tokens
                tokens_out = response.usage.output_tokens
                
                # Log the API usage with podcast_id
                await ai_tracker.log_usage(
                    workflow=workflow,
                    model=model,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    execution_time=execution_time,
                    endpoint="anthropic.messages.create",
                    related_pitch_gen_id=related_pitch_gen_id,
                    related_campaign_id=related_campaign_id,
                    related_media_id=related_media_id,
                )
                
                # Return the content
                return content_text
                
            except Exception as e:
                last_exception = e
                retry_count += 1
                
                # Log the error with retry information
                if retry_count <= max_retries:
                    logging.warning(f"Error in Anthropic API call (attempt {retry_count}/{max_retries}): {e}. "
                                   f"Retrying in {retry_delay} seconds...")
                    
                    # Wait before retrying with exponential backoff
                    await asyncio.sleep(retry_delay)
                    retry_delay *= 2  # Double the delay for next attempt
                else:
                    # We've exhausted all retries
                    logging.error(f"Error in generate_content_with_claude after {max_retries} retries: {e}")
                    raise Exception(
                        "Failed to generate message using Anthropic API.") from e

    async def get_structured_data(self, 
                                  prompt_template_str: str,
                                  user_query: str,
                                  output_model: Any, 
                                  temperature: float = 0.1,
                                  model: str = "claude-3-haiku-20240307",
                                  workflow: str = "structured_output",
                                  related_pitch_gen_id: Optional[int] = None,
                                  related_campaign_id: Optional[uuid.UUID] = None, 
                                  related_media_id: Optional[int] = None,
                                  max_retries: int = 3, 
                                  initial_retry_delay: int = 2) -> Optional[Any]:
        from langchain_anthropic import ChatAnthropic
        from langchain_core.output_parsers import PydanticOutputParser 
        from langchain_core.prompts import PromptTemplate

        parser = PydanticOutputParser(pydantic_object=output_model)
        format_instructions = parser.get_format_instructions()
        
        prompt_template = PromptTemplate(
            template=prompt_template_str, 
            input_variables=["user_query"],
            partial_variables={"format_instructions": format_instructions}
        )
        
        approx_input_for_logging = prompt_template_str + user_query + format_instructions

        retry_count = 0
        retry_delay = initial_retry_delay
        last_exception = None

        while retry_count <= max_retries:
            try:
                start_time = time.time()

                llm_for_structured_output = ChatAnthropic(
                    model=model,
                    api_key=ANTHROPIC_API_KEY,
                    temperature=temperature,
                    max_tokens_to_sample=4096
                )
                
                chain = prompt_template | llm_for_structured_output.with_structured_output(output_model)
                
                response_obj = await asyncio.to_thread(chain.invoke, {"user_query": user_query})

                execution_time = time.time() - start_time
                # This is an approximation of token usage for logging purposes
                tokens_in = len(approx_input_for_logging) // 4 
                tokens_out = len(response_obj.model_dump_json()) // 4

                await ai_tracker.log_usage(
                    workflow=workflow,
                    model=model,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    execution_time=execution_time,
                    endpoint="anthropic.structured_output",
                    related_pitch_gen_id=related_pitch_gen_id,
                    related_campaign_id=related_campaign_id,
                    related_media_id=related_media_id
                )
                return response_obj
            except Exception as e:
                last_exception = e
                retry_count += 1
                if retry_count <= max_retries:
                    logging.warning(f"Error in Anthropic structured output API call (attempt {retry_count}/{max_retries}): {e}. "
                                   f"Retrying in {retry_delay} seconds...")
                    await asyncio.sleep(retry_delay)
                    retry_delay *= 2
                else:
                    logging.error(f"Error in get_structured_data after {max_retries} retries: {e}")
                    raise Exception(f"Failed to get structured data using Anthropic API after {max_retries} retries.") from e
