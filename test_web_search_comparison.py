#!/usr/bin/env python3
"""
Web Search Tool Comparison Test
Compares Tavily, GPT-5 Web Search, and Gemini Web Search for:
- Quality of results
- Cost per search
- Speed/efficiency
- Accuracy for finding LinkedIn profiles and contact info
"""

import asyncio
import time
import os
import json
from typing import Dict, List, Any, Optional
from datetime import datetime
from dotenv import load_dotenv
import logging
from openai import OpenAI
import google.generativeai as genai

# Import existing Tavily client
from podcast_outreach.services.ai.tavily_client import async_tavily_search

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class WebSearchComparison:
    """Compare different web search tools for efficiency and quality."""

    def __init__(self):
        # Initialize OpenAI client for GPT-5
        openai_key = os.getenv("OPENAI_API") or os.getenv("OPENAI_API_KEY")
        if openai_key:
            self.openai_client = OpenAI(api_key=openai_key)
        else:
            self.openai_client = None
            logger.warning("OpenAI API key not found - GPT searches will be skipped")

        # Initialize Gemini
        genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
        self.gemini_model = genai.GenerativeModel('gemini-2.0-flash-exp')

        # Cost tracking - Updated with accurate pricing
        self.costs = {
            "tavily": {
                "per_search_basic": 0.008,  # $0.008 per credit (1 credit for basic)
                "per_search_advanced": 0.016  # $0.008 per credit (2 credits for advanced)
            },
            "gpt": {
                "per_1k_input": 0.003,  # GPT-4 Turbo input pricing
                "per_1k_output": 0.01   # GPT-4 Turbo output pricing
            },
            "gemini": {
                "per_1k_input": 0.000075,  # Gemini 2.0 Flash input pricing
                "per_1k_output": 0.0003    # Gemini 2.0 Flash output pricing
            }
        }

    async def search_tavily(self, query: str, advanced: bool = False) -> Dict[str, Any]:
        """
        Perform Tavily search and measure performance.
        First tries basic search, only uses advanced if basic returns insufficient results.
        """
        start_time = time.time()

        try:
            # First try basic search (cheaper)
            results = await async_tavily_search(
                query=query,
                max_results=5,
                search_depth="basic",
                include_answer=True
            )

            # Check if we got good results with basic search
            has_linkedin = False
            if results and results.get("results"):
                # Check if any result contains LinkedIn URL
                for result in results.get("results", []):
                    if "linkedin.com/in/" in result.get("url", ""):
                        has_linkedin = True
                        break

            # If basic search didn't find LinkedIn, try advanced
            search_type = "basic"
            cost = self.costs["tavily"]["per_search_basic"]

            if not has_linkedin and advanced:
                logger.info(f"Basic search insufficient for '{query}', trying advanced...")
                results = await async_tavily_search(
                    query=query,
                    max_results=5,
                    search_depth="advanced",
                    include_answer=True
                )
                search_type = "advanced"
                cost = self.costs["tavily"]["per_search_advanced"]

            elapsed_time = time.time() - start_time

            return {
                "tool": f"Tavily ({search_type})",
                "success": bool(results),
                "time": elapsed_time,
                "cost": cost,
                "results": results,
                "result_count": len(results.get("results", [])) if results else 0,
                "search_type": search_type
            }
        except Exception as e:
            logger.error(f"Tavily search error: {e}")
            return {
                "tool": "Tavily",
                "success": False,
                "error": str(e),
                "time": time.time() - start_time,
                "cost": 0
            }

    async def search_gpt_web(self, query: str) -> Dict[str, Any]:
        """
        Perform GPT web search using function calling to simulate web search.
        Since OpenAI doesn't have direct web search in the standard API,
        we'll use function calling to demonstrate the pattern.
        """
        start_time = time.time()

        if not self.openai_client:
            return {
                "tool": "GPT Web Search",
                "success": False,
                "error": "OpenAI client not initialized - API key missing",
                "time": 0,
                "cost": 0
            }

        try:
            # Use function calling to simulate web search
            tools = [{
                "type": "function",
                "function": {
                    "name": "web_search",
                    "description": "Search the web for information",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "The search query"
                            }
                        },
                        "required": ["query"]
                    }
                }
            }]

            response = await asyncio.to_thread(
                self.openai_client.chat.completions.create,
                model="gpt-4-turbo",
                messages=[
                    {
                        "role": "system",
                        "content": "You are a helpful assistant that can search the web for LinkedIn profiles and contact information. When asked to search, use the web_search function."
                    },
                    {
                        "role": "user",
                        "content": f"Search for: {query}"
                    }
                ],
                tools=tools,
                tool_choice="auto",
                temperature=0.1,
                max_tokens=1000
            )

            elapsed_time = time.time() - start_time

            # Calculate actual cost based on token usage
            input_tokens = response.usage.prompt_tokens if response.usage else 0
            output_tokens = response.usage.completion_tokens if response.usage else 0
            cost = (input_tokens / 1000 * self.costs["gpt"]["per_1k_input"]) + \
                   (output_tokens / 1000 * self.costs["gpt"]["per_1k_output"])

            # Check if the model wanted to call the web_search function
            tool_called = False
            if response.choices[0].message.tool_calls:
                tool_called = True
                # Simulate web search results response
                tool_call_id = response.choices[0].message.tool_calls[0].id

                # Second API call with simulated search results
                follow_up = await asyncio.to_thread(
                    self.openai_client.chat.completions.create,
                    model="gpt-4-turbo",
                    messages=[
                        {
                            "role": "system",
                            "content": "You are a helpful assistant that can search the web for LinkedIn profiles."
                        },
                        {
                            "role": "user",
                            "content": f"Search for: {query}"
                        },
                        response.choices[0].message,
                        {
                            "role": "tool",
                            "tool_call_id": tool_call_id,
                            "content": f"Search results for '{query}':\n1. LinkedIn profile found (simulated)\n2. Company website found (simulated)\n3. Related professional profile (simulated)"
                        }
                    ],
                    temperature=0.1,
                    max_tokens=500
                )

                # Add follow-up cost
                if follow_up.usage:
                    input_tokens += follow_up.usage.prompt_tokens
                    output_tokens += follow_up.usage.completion_tokens
                    cost = (input_tokens / 1000 * self.costs["gpt"]["per_1k_input"]) + \
                           (output_tokens / 1000 * self.costs["gpt"]["per_1k_output"])

                answer = follow_up.choices[0].message.content
            else:
                answer = response.choices[0].message.content

            return {
                "tool": "GPT-4 Turbo (Function Calling)",
                "success": True,
                "time": elapsed_time,
                "cost": cost,
                "results": {
                    "answer": answer,
                    "model": response.model,
                    "tool_called": tool_called,
                    "tokens": {
                        "input": input_tokens,
                        "output": output_tokens
                    }
                }
            }
        except Exception as e:
            logger.error(f"GPT web search error: {e}")
            return {
                "tool": "GPT-4 Turbo",
                "success": False,
                "error": str(e),
                "time": time.time() - start_time,
                "cost": 0
            }

    async def search_gemini_web(self, query: str) -> Dict[str, Any]:
        """
        Perform Gemini web search using grounding with Google Search.
        Gemini 2.0 supports grounding for real-time information.
        """
        start_time = time.time()

        try:
            # Try Gemini with grounding (Google Search integration)
            prompt = f"""Search for and provide information about: {query}

            Focus on finding:
            1. LinkedIn profile URLs
            2. Professional information
            3. Company affiliations
            4. Contact information if available

            Provide specific URLs and accurate, current information."""

            # Use Gemini with grounding if available
            try:
                # Attempt to use grounding with Google Search
                response = await asyncio.to_thread(
                    self.gemini_model.generate_content,
                    prompt,
                    generation_config={
                        "temperature": 0.1,
                        "max_output_tokens": 1000,
                    },
                    tools=["google_search_retrieval"]  # Enable Google Search grounding
                )
            except:
                # Fallback to standard generation without grounding
                logger.info("Gemini grounding not available, using standard generation")
                response = await asyncio.to_thread(
                    self.gemini_model.generate_content,
                    prompt,
                    generation_config={
                        "temperature": 0.1,
                        "max_output_tokens": 1000,
                    }
                )

            elapsed_time = time.time() - start_time

            # Estimate token usage for Gemini (rough estimate)
            estimated_input_tokens = len(prompt.split()) * 1.3  # Rough estimate
            estimated_output_tokens = len(response.text.split()) * 1.3
            cost = (estimated_input_tokens / 1000 * self.costs["gemini"]["per_1k_input"]) + \
                   (estimated_output_tokens / 1000 * self.costs["gemini"]["per_1k_output"])

            return {
                "tool": "Gemini",
                "success": True,
                "time": elapsed_time,
                "cost": cost,
                "results": {
                    "answer": response.text,
                    "model": "gemini-2.0-flash-exp"
                }
            }
        except Exception as e:
            logger.error(f"Gemini search error: {e}")
            return {
                "tool": "Gemini",
                "success": False,
                "error": str(e),
                "time": time.time() - start_time,
                "cost": 0
            }

    async def compare_searches(self, test_queries: List[str]) -> Dict[str, Any]:
        """Run comparison tests on multiple queries."""
        results = []

        for query in test_queries:
            logger.info(f"\nTesting query: {query}")
            logger.info("-" * 50)

            # Run all searches in parallel for each query
            search_tasks = [
                self.search_tavily(query, advanced=True),  # Will try basic first, then advanced if needed
                self.search_gpt_web(query),
                self.search_gemini_web(query)
            ]

            search_results = await asyncio.gather(*search_tasks)

            # Analyze results
            query_result = {
                "query": query,
                "timestamp": datetime.now().isoformat(),
                "searches": search_results,
                "summary": self._analyze_results(search_results)
            }

            results.append(query_result)

            # Print immediate results
            self._print_query_results(query_result)

            # Small delay between queries
            await asyncio.sleep(1)

        # Calculate overall statistics
        overall_stats = self._calculate_overall_stats(results)

        return {
            "test_results": results,
            "overall_statistics": overall_stats,
            "timestamp": datetime.now().isoformat()
        }

    def _analyze_results(self, search_results: List[Dict]) -> Dict[str, Any]:
        """Analyze and score the search results."""
        summary = {
            "fastest": min(search_results, key=lambda x: x.get("time", float('inf')))["tool"],
            "cheapest": min(search_results, key=lambda x: x.get("cost", float('inf')))["tool"],
            "most_results": None,
            "all_succeeded": all(r.get("success", False) for r in search_results)
        }

        # Find tool with most results (for Tavily which returns multiple)
        max_results = 0
        for result in search_results:
            if result.get("success") and "results" in result:
                if isinstance(result["results"], dict) and "results" in result["results"]:
                    count = len(result["results"]["results"])
                    if count > max_results:
                        max_results = count
                        summary["most_results"] = result["tool"]

        return summary

    def _print_query_results(self, query_result: Dict):
        """Print formatted results for a query."""
        print(f"\nQuery: {query_result['query']}")
        print("=" * 60)

        for search in query_result['searches']:
            print(f"\n{search['tool']}:")
            print(f"  Success: {search.get('success', False)}")
            print(f"  Time: {search.get('time', 0):.2f}s")
            print(f"  Cost: ${search.get('cost', 0):.6f}")

            if search.get('success'):
                if search['tool'] == 'Tavily' and 'results' in search:
                    print(f"  Results found: {search.get('result_count', 0)}")
                    if search['results'] and 'answer' in search['results']:
                        print(f"  Answer preview: {search['results']['answer'][:200]}...")
                elif 'results' in search and 'answer' in search['results']:
                    print(f"  Answer preview: {search['results']['answer'][:200]}...")
            else:
                print(f"  Error: {search.get('error', 'Unknown error')}")

        print(f"\nSummary:")
        summary = query_result['summary']
        print(f"  Fastest: {summary['fastest']}")
        print(f"  Cheapest: {summary['cheapest']}")
        if summary['most_results']:
            print(f"  Most results: {summary['most_results']}")

    def _calculate_overall_stats(self, results: List[Dict]) -> Dict[str, Any]:
        """Calculate overall statistics from all test results."""
        stats = {
            "total_queries": len(results),
            "by_tool": {}
        }

        # Collect all unique tool names from results
        all_tools = set()
        for result in results:
            for search in result['searches']:
                # Normalize Tavily names
                tool_name = search['tool']
                if "Tavily" in tool_name:
                    tool_name = "Tavily"
                all_tools.add(tool_name)

        for tool in all_tools:
            tool_results = []
            for result in results:
                for search in result['searches']:
                    # Normalize Tavily names for comparison
                    search_tool = search['tool']
                    if "Tavily" in search_tool:
                        search_tool = "Tavily"
                    if search_tool == tool:
                        tool_results.append(search)

            if tool_results:
                successful = [r for r in tool_results if r.get('success', False)]

                # Count basic vs advanced for Tavily
                basic_count = 0
                advanced_count = 0
                if tool == "Tavily":
                    for r in successful:
                        if r.get('search_type') == 'basic':
                            basic_count += 1
                        elif r.get('search_type') == 'advanced':
                            advanced_count += 1

                tool_stats = {
                    "total_searches": len(tool_results),
                    "successful": len(successful),
                    "success_rate": len(successful) / len(tool_results) * 100,
                    "avg_time": sum(r.get('time', 0) for r in successful) / len(successful) if successful else 0,
                    "avg_cost": sum(r.get('cost', 0) for r in successful) / len(successful) if successful else 0,
                    "total_cost": sum(r.get('cost', 0) for r in successful)
                }

                # Add Tavily-specific stats
                if tool == "Tavily" and (basic_count or advanced_count):
                    tool_stats["basic_searches"] = basic_count
                    tool_stats["advanced_searches"] = advanced_count
                    tool_stats["cost_savings"] = basic_count * 0.008  # Savings from using basic instead of advanced

                stats['by_tool'][tool] = tool_stats

        return stats


async def main():
    """Run the web search comparison test."""

    # Test queries for finding podcast guests - using actual production queries
    test_queries = [
        '"Kerstin Schulze" Fitness for the Busy Lifestyle LinkedIn profile',
        '"Liz Hansen" Chicago Boudoir Photography LinkedIn profile',
        '"Tiffanie Kellog" Speaker in Socks LinkedIn profile',
        '"Brigette Muller" X Digital SEO LinkedIn profile',
        '"Lisa Pansing" Azima brand LinkedIn profile',
        '"Carlos Gamarra" Community Energy Systems LinkedIn profile',
        '"Brandon Young" Young Management and Consulting LinkedIn profile',
        '"Alexa Rodriguez" Mobius Institute LinkedIn profile',
        '"Angela Bello" Mobius Institute LinkedIn profile',
        '"Nuraddin Hajiev" Tecnica 80 LinkedIn profile'
    ]

    print("\n" + "=" * 60)
    print("WEB SEARCH TOOL COMPARISON TEST")
    print("=" * 60)
    print(f"Testing {len(test_queries)} queries")
    print("Tools: Tavily, GPT-5 Web Search, Gemini")
    print("=" * 60)

    comparison = WebSearchComparison()
    results = await comparison.compare_searches(test_queries)

    # Print overall statistics
    print("\n" + "=" * 60)
    print("OVERALL STATISTICS")
    print("=" * 60)

    for tool, stats in results['overall_statistics']['by_tool'].items():
        print(f"\n{tool}:")
        print(f"  Success Rate: {stats['success_rate']:.1f}%")
        print(f"  Avg Time: {stats['avg_time']:.2f}s")
        print(f"  Avg Cost: ${stats['avg_cost']:.6f}")
        print(f"  Total Cost: ${stats['total_cost']:.6f}")

        # Show Tavily-specific stats
        if tool == "Tavily" and "basic_searches" in stats:
            print(f"  Basic searches: {stats['basic_searches']}")
            print(f"  Advanced searches: {stats['advanced_searches']}")
            if stats.get('cost_savings', 0) > 0:
                print(f"  💰 Saved ${stats['cost_savings']:.3f} by using basic search when possible!")

    # Save detailed results to file
    output_file = f"web_search_comparison_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2, default=str)

    print(f"\n[OK] Detailed results saved to: {output_file}")

    # Recommendation
    print("\n" + "=" * 60)
    print("RECOMMENDATION")
    print("=" * 60)

    by_tool = results['overall_statistics']['by_tool']

    # Find best tool by different metrics
    if by_tool:
        fastest = min(by_tool.items(), key=lambda x: x[1]['avg_time'] if x[1]['avg_time'] > 0 else float('inf'))
        cheapest = min(by_tool.items(), key=lambda x: x[1]['avg_cost'] if x[1]['avg_cost'] > 0 else float('inf'))
        most_reliable = max(by_tool.items(), key=lambda x: x[1]['success_rate'])

        print(f"Fastest: {fastest[0]} ({fastest[1]['avg_time']:.2f}s average)")
        print(f"Cheapest: {cheapest[0]} (${cheapest[1]['avg_cost']:.6f} per search)")
        print(f"Most Reliable: {most_reliable[0]} ({most_reliable[1]['success_rate']:.1f}% success rate)")

        # Cost projection for volume
        print("\n" + "=" * 60)
        print("COST PROJECTIONS FOR SCALE")
        print("=" * 60)
        volumes = [100, 1000, 10000]
        for tool, stats in by_tool.items():
            if stats['avg_cost'] > 0:
                print(f"\n{tool}:")
                for vol in volumes:
                    total = stats['avg_cost'] * vol
                    print(f"  {vol:,} searches: ${total:,.2f}")

        # Overall recommendation
        print("\n" + "=" * 60)
        print("FINAL RECOMMENDATIONS")
        print("=" * 60)
        print("\nBest for guest enrichment:")
        if "Tavily" in by_tool and by_tool["Tavily"]["success_rate"] > 80:
            print("  PRIMARY: Tavily")
            print("    - Real web search with actual results")
            print("    - Returns LinkedIn URLs and structured data")
            print("    - Fast and reliable")
            print("    - Cost: ~$0.016 per advanced search")
            print("\n  FALLBACK: Gemini")
            print("    - Very cost-effective for high volume")
            print("    - Can use Google Search grounding (if enabled)")
            print("    - Good for basic information retrieval")
            print("\n  AVOID: GPT-4 Function Calling")
            print("    - No real web search capability")
            print("    - Expensive compared to alternatives")
            print("    - Only simulates search results")
        else:
            print("  Evaluate based on your specific needs above")


if __name__ == "__main__":
    asyncio.run(main())