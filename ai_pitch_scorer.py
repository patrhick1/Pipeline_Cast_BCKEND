"""
AI-Powered Pitch Quality Scorer

Uses Claude 3.5 Sonnet to intelligently score pitch emails against
the rubric generated from successful pitches.

Author: Claude
Date: 2025-09-24
"""

import os
import json
import logging
from typing import Dict, Any, List
from datetime import datetime
from dataclasses import dataclass, field
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# LangChain imports
from langchain_anthropic import ChatAnthropic
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import SystemMessage, HumanMessage

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class PitchScore:
    """Represents the AI-generated score and analysis of a pitch email."""
    pitch_id: str
    total_score: float
    dimension_scores: Dict[str, float]
    strengths: List[str] = field(default_factory=list)
    weaknesses: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)
    passes_threshold: bool = False
    is_excellent: bool = False
    ai_analysis: str = ""
    detailed_feedback: Dict[str, Any] = field(default_factory=dict)


class AIPitchScorer:
    """Uses Claude to score pitch emails against the quality rubric."""

    def __init__(self, rubric_path: str = None):
        """
        Initialize the AI scorer with a rubric and Claude.

        Args:
            rubric_path: Path to the JSON rubric file
        """
        # Load the rubric
        if rubric_path is None:
            rubric_path = self._find_latest_rubric()

        self.rubric = self._load_rubric(rubric_path)
        self.passing_score = self.rubric['scoring_guidelines']['passing_score']
        self.excellence_threshold = self.rubric['scoring_guidelines']['excellence_threshold']

        # Initialize Claude
        api_key = os.getenv('ANTHROPIC_API')
        if not api_key:
            raise ValueError("ANTHROPIC_API not found in environment variables")

        self.llm = ChatAnthropic(
            model="claude-3-5-sonnet-20241022",
            anthropic_api_key=api_key,
            temperature=0.1,  # Low temperature for consistent scoring
            max_tokens=2000
        )

        logger.info("AI Pitch Scorer initialized with Claude 3.5 Sonnet")

    def _find_latest_rubric(self) -> str:
        """Find the most recent rubric file."""
        export_dir = "airtable_exports"
        rubric_files = [f for f in os.listdir(export_dir) if f.startswith("pitch_quality_rubric_")]
        if not rubric_files:
            raise FileNotFoundError("No rubric files found. Please run analyze_successful_pitches.py first.")

        latest_file = sorted(rubric_files)[-1]
        return os.path.join(export_dir, latest_file)

    def _load_rubric(self, rubric_path: str) -> Dict[str, Any]:
        """Load the rubric from JSON file."""
        with open(rubric_path, 'r', encoding='utf-8') as f:
            return json.load(f)

    def score_pitch(self, pitch_text: str, pitch_id: str = None) -> PitchScore:
        """
        Score a single pitch using Claude's intelligence.

        Args:
            pitch_text: The pitch email text to score
            pitch_id: Optional identifier for the pitch

        Returns:
            PitchScore object with detailed AI-powered scoring
        """
        if pitch_id is None:
            pitch_id = f"pitch_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

        # Build the scoring prompt
        scoring_prompt = self._build_scoring_prompt(pitch_text)

        # Get Claude's analysis
        try:
            response = self.llm.invoke(scoring_prompt)
            analysis = response.content

            # Parse the structured response
            score_data = self._parse_ai_response(analysis, pitch_text)

            return PitchScore(
                pitch_id=pitch_id,
                total_score=score_data['total_score'],
                dimension_scores=score_data['dimension_scores'],
                strengths=score_data['strengths'],
                weaknesses=score_data['weaknesses'],
                recommendations=score_data['recommendations'],
                passes_threshold=score_data['total_score'] >= self.passing_score,
                is_excellent=score_data['total_score'] >= self.excellence_threshold,
                ai_analysis=analysis,
                detailed_feedback=score_data['detailed_feedback']
            )

        except Exception as e:
            logger.error(f"Error getting AI analysis: {e}")
            # Return a default low score if AI fails
            return PitchScore(
                pitch_id=pitch_id,
                total_score=0.0,
                dimension_scores={},
                strengths=[],
                weaknesses=["Could not analyze pitch"],
                recommendations=["Please try again"],
                passes_threshold=False,
                is_excellent=False,
                ai_analysis=f"Error: {str(e)}",
                detailed_feedback={}
            )

    def _build_scoring_prompt(self, pitch_text: str) -> str:
        """Build the prompt for Claude to score the pitch."""

        # Create the rubric summary for Claude
        rubric_summary = self._create_rubric_summary()

        prompt = f"""You are an expert podcast pitch evaluator. Score this pitch email against the quality rubric derived from 116 successful podcast pitches.

RUBRIC BASED ON SUCCESSFUL PITCHES:
{rubric_summary}

SCORING GUIDELINES:
- Total possible score: 100
- Passing score: {self.passing_score}
- Excellence threshold: {self.excellence_threshold}
- Be strict but fair in your evaluation
- Look for natural language patterns, not exact matches
- Consider the overall effectiveness and persuasiveness

PITCH TO EVALUATE:
---
{pitch_text}
---

Provide your analysis in this EXACT JSON format:
{{
    "total_score": <number 0-100>,
    "dimension_scores": {{
        "Personalization": <number 0-100>,
        "Value Proposition": <number 0-100>,
        "Structure Clarity": <number 0-100>,
        "Professional Tone": <number 0-100>,
        "Call To Action": <number 0-100>
    }},
    "strengths": [
        "<specific strength 1>",
        "<specific strength 2>",
        "<specific strength 3>"
    ],
    "weaknesses": [
        "<specific weakness 1>",
        "<specific weakness 2>",
        "<specific weakness 3>"
    ],
    "recommendations": [
        "<specific improvement 1>",
        "<specific improvement 2>",
        "<specific improvement 3>"
    ],
    "detailed_feedback": {{
        "Personalization": [
            "Has host greeting: <yes/no - explain>",
            "References specific episode: <yes/no - explain>",
            "Shows audience understanding: <yes/no - explain>",
            "Personal connection: <yes/no - explain>"
        ],
        "Value Proposition": [
            "Guest credentials clear: <yes/no - explain>",
            "Specific topics provided: <yes/no - explain>",
            "Audience benefit explained: <yes/no - explain>",
            "Actionable content promised: <yes/no - explain>"
        ],
        "Structure Clarity": [
            "Optimal length (200-400 words): <yes/no - actual word count>",
            "Well-organized paragraphs: <yes/no - explain>",
            "Uses formatting (bullets/lists): <yes/no - explain>",
            "Clear and readable: <yes/no - explain>"
        ],
        "Professional Tone": [
            "Appropriate greeting: <yes/no - explain>",
            "Shows alignment with show: <yes/no - explain>",
            "Respectful closing: <yes/no - explain>"
        ],
        "Call To Action": [
            "Clear ask for guest spot: <yes/no - explain>",
            "Shows flexibility: <yes/no - explain>",
            "Offers next steps: <yes/no - explain>"
        ]
    }}
}}

Remember: The most successful pitches (from our analysis of 116 real pitches) ALWAYS:
1. Address the host by name
2. Reference specific episodes or content
3. Show clear understanding of the audience
4. Provide 2-3 specific talking points
5. Keep it concise (250-350 words ideal)

Respond with ONLY the JSON object, no additional text."""

        return prompt

    def _create_rubric_summary(self) -> str:
        """Create a summary of the rubric for Claude."""
        summary_lines = []

        for dim_key, dimension in self.rubric['quality_dimensions'].items():
            dim_name = dim_key.split('_', 1)[1].replace('_', ' ').title()
            weight = int(dimension['weight'] * 100)
            summary_lines.append(f"\n{dim_name} ({weight}% weight):")

            for criteria_key, criteria in dimension['criteria'].items():
                required = " [REQUIRED]" if criteria.get('required') else ""
                summary_lines.append(f"  - {criteria['description']}{required}")

        return "\n".join(summary_lines)

    def _parse_ai_response(self, response_text: str, pitch_text: str) -> Dict[str, Any]:
        """Parse Claude's JSON response."""
        try:
            # Try to extract JSON from the response
            # Sometimes Claude adds text before/after the JSON
            import re
            json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
            if json_match:
                json_str = json_match.group()
                return json.loads(json_str)
            else:
                # If no JSON found, try parsing the whole response
                return json.loads(response_text)

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse AI response as JSON: {e}")
            logger.debug(f"Response was: {response_text}")

            # Fallback: Create a basic score based on pitch length and structure
            word_count = len(pitch_text.split())
            has_greeting = pitch_text.lower().startswith(('hi', 'hey', 'hello', 'dear'))

            fallback_score = 20  # Base score
            if has_greeting:
                fallback_score += 10
            if 200 <= word_count <= 400:
                fallback_score += 10

            return {
                'total_score': fallback_score,
                'dimension_scores': {
                    'Personalization': 20,
                    'Value Proposition': 20,
                    'Structure Clarity': 20,
                    'Professional Tone': 20,
                    'Call To Action': 20
                },
                'strengths': ["Pitch submitted"],
                'weaknesses': ["Could not fully analyze - AI response parsing failed"],
                'recommendations': ["Ensure pitch follows standard format"],
                'detailed_feedback': {
                    'error': 'AI response parsing failed',
                    'raw_response': response_text[:500]
                }
            }

    def generate_report(self, score: PitchScore) -> str:
        """
        Generate a human-readable report for a pitch score.

        Args:
            score: PitchScore object

        Returns:
            Formatted report string
        """
        report = []
        report.append("=" * 60)
        report.append(f"AI PITCH QUALITY SCORE REPORT")
        report.append(f"Pitch ID: {score.pitch_id}")
        report.append("=" * 60)
        report.append("")

        # Overall Score
        report.append(f"TOTAL SCORE: {score.total_score}/100")

        if score.is_excellent:
            report.append("Rating: *** EXCELLENT")
        elif score.passes_threshold:
            report.append("Rating: ** GOOD (Passes Threshold)")
        else:
            report.append("Rating: * NEEDS IMPROVEMENT")

        report.append("")
        report.append("-" * 60)
        report.append("DIMENSION SCORES:")
        report.append("-" * 60)

        for dimension, score_val in score.dimension_scores.items():
            stars = "*" * int(score_val / 20)  # 0-5 stars based on score
            report.append(f"{dimension}: {score_val:.1f}/100 {stars}")

        if score.strengths:
            report.append("")
            report.append("-" * 60)
            report.append("STRENGTHS:")
            report.append("-" * 60)
            for strength in score.strengths:
                report.append(f"+ {strength}")

        if score.weaknesses:
            report.append("")
            report.append("-" * 60)
            report.append("AREAS FOR IMPROVEMENT:")
            report.append("-" * 60)
            for weakness in score.weaknesses:
                report.append(f"- {weakness}")

        if score.recommendations:
            report.append("")
            report.append("-" * 60)
            report.append("RECOMMENDATIONS:")
            report.append("-" * 60)
            for i, rec in enumerate(score.recommendations, 1):
                report.append(f"{i}. {rec}")

        if score.detailed_feedback:
            report.append("")
            report.append("-" * 60)
            report.append("DETAILED AI ANALYSIS:")
            report.append("-" * 60)
            for dimension, feedback_items in score.detailed_feedback.items():
                report.append(f"\n{dimension}:")
                if isinstance(feedback_items, list):
                    for item in feedback_items:
                        report.append(f"  • {item}")
                else:
                    report.append(f"  {feedback_items}")

        report.append("")
        report.append("=" * 60)

        return "\n".join(report)

    def compare_pitches(self, pitch1: str, pitch2: str) -> Dict[str, Any]:
        """
        Use Claude to compare two pitches and determine which is better.

        Args:
            pitch1: First pitch text
            pitch2: Second pitch text

        Returns:
            Comparison results from Claude's analysis
        """
        comparison_prompt = f"""Compare these two podcast pitch emails and determine which is more effective based on successful pitch patterns.

PITCH 1:
---
{pitch1}
---

PITCH 2:
---
{pitch2}
---

Analyze both pitches and respond with this JSON format:
{{
    "pitch1_score": <number 0-100>,
    "pitch2_score": <number 0-100>,
    "winner": "Pitch 1" or "Pitch 2",
    "winning_margin": <score difference>,
    "pitch1_strengths": ["strength1", "strength2"],
    "pitch2_strengths": ["strength1", "strength2"],
    "pitch1_weaknesses": ["weakness1", "weakness2"],
    "pitch2_weaknesses": ["weakness1", "weakness2"],
    "key_difference": "<main factor that made the winner better>"
}}

Base your scoring on: personalization, value proposition, structure, tone, and call-to-action.
Respond with ONLY the JSON object."""

        try:
            response = self.llm.invoke(comparison_prompt)
            return self._parse_ai_response(response.content, "")
        except Exception as e:
            logger.error(f"Error comparing pitches: {e}")
            return {
                "error": str(e),
                "pitch1_score": 0,
                "pitch2_score": 0,
                "winner": "Unable to determine"
            }


def test_ai_scorer():
    """Test the AI scorer with a sample pitch."""

    sample_pitch = """Hi Sarah,

I just listened to your recent episode about scaling startups and your insights on maintaining culture during growth really resonated with me.

I'd love to introduce you to Dr. Anna Mitchell, a business psychologist who has helped over 200 companies navigate growth transitions. With 15 years researching organizational behavior, she offers unique perspectives on the human side of scaling.

Anna could share with your audience:
• The 3 psychological phases every scaling company goes through
• How to identify early warning signs of culture breakdown
• Practical frameworks for maintaining team cohesion during rapid growth

Her approach combines academic research with real-world application, providing your listeners with actionable strategies they can implement immediately.

Would you be interested in having Anna share these insights on your show? I'm happy to provide more details or schedule a brief call at your convenience.

Best regards,
Alex"""

    scorer = AIPitchScorer()
    score = scorer.score_pitch(sample_pitch, "test_001")

    print(f"Total Score: {score.total_score}/100")
    print(f"Pass Threshold: {score.passes_threshold}")
    print(f"\nDimension Scores:")
    for dim, score_val in score.dimension_scores.items():
        print(f"  {dim}: {score_val:.1f}/100")

    print(f"\nStrengths:")
    for s in score.strengths:
        print(f"  + {s}")

    print(f"\nWeaknesses:")
    for w in score.weaknesses:
        print(f"  - {w}")

    print(f"\nRecommendations:")
    for r in score.recommendations:
        print(f"  → {r}")


if __name__ == "__main__":
    test_ai_scorer()