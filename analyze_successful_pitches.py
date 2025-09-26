"""
Analyze Successful Pitch Emails and Generate Quality Rubric

This script analyzes successful pitch emails from Airtable to identify
patterns and create a rubric for evaluating pitch quality.

Author: Claude
Date: 2025-09-24
"""

import os
import re
import json
import statistics
from collections import Counter, defaultdict
from typing import List, Dict, Any, Tuple
from datetime import datetime
import logging

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class PitchAnalyzer:
    """Analyzes successful pitch emails to extract patterns and quality indicators."""

    def __init__(self, pitch_file_path: str):
        """
        Initialize the analyzer with a path to the pitch emails file.

        Args:
            pitch_file_path: Path to the text file containing pitch emails
        """
        self.pitch_file_path = pitch_file_path
        self.pitches = []
        self.patterns = {}

    def load_pitches(self) -> List[str]:
        """Load and parse pitch emails from the text file."""
        logger.info(f"Loading pitches from {self.pitch_file_path}")

        with open(self.pitch_file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # Split by the pitch delimiter
        pitch_sections = content.split('--- PITCH EMAIL #')

        # Skip the header and process each pitch
        for section in pitch_sections[1:]:  # Skip header
            # Extract the actual pitch content
            lines = section.split('\n')
            if len(lines) > 1:
                # Skip the number line and delimiter at the end
                pitch_text = '\n'.join(lines[1:]).split('----------------------------------------')[0].strip()
                if pitch_text:
                    self.pitches.append(pitch_text)

        logger.info(f"Loaded {len(self.pitches)} pitches successfully")
        return self.pitches

    def analyze_structure(self) -> Dict[str, Any]:
        """Analyze the structural patterns of successful pitches."""
        structure_analysis = {
            'opening_patterns': [],
            'closing_patterns': [],
            'paragraph_counts': [],
            'word_counts': [],
            'sentence_counts': [],
            'bullet_points_usage': 0,
            'numbered_lists_usage': 0
        }

        for pitch in self.pitches:
            # Analyze opening (first paragraph)
            paragraphs = [p.strip() for p in pitch.split('\n\n') if p.strip()]
            if paragraphs:
                opening = paragraphs[0][:100]  # First 100 chars
                structure_analysis['opening_patterns'].append(opening)

                # Check closing
                closing = paragraphs[-1][:100]
                structure_analysis['closing_patterns'].append(closing)

            # Count structural elements
            structure_analysis['paragraph_counts'].append(len(paragraphs))
            structure_analysis['word_counts'].append(len(pitch.split()))
            structure_analysis['sentence_counts'].append(len(re.split(r'[.!?]+', pitch)))

            # Check for bullet points or numbered lists
            if re.search(r'^\s*[-•*]\s+', pitch, re.MULTILINE):
                structure_analysis['bullet_points_usage'] += 1
            if re.search(r'^\s*\d+\.\s+', pitch, re.MULTILINE):
                structure_analysis['numbered_lists_usage'] += 1

        return structure_analysis

    def analyze_personalization(self) -> Dict[str, Any]:
        """Analyze personalization patterns in successful pitches."""
        personalization = {
            'episode_references': 0,
            'host_name_mentions': 0,
            'show_name_mentions': 0,
            'specific_topic_mentions': 0,
            'audience_references': 0,
            'personal_connection_phrases': []
        }

        # Common patterns indicating personalization
        episode_patterns = [
            r'listened to your (episode|show|podcast)',
            r'recent episode',
            r'your discussion about',
            r'your conversation with',
            r'finished listening'
        ]

        audience_patterns = [
            r'your audience',
            r'your listeners',
            r'your community',
            r'your viewers'
        ]

        connection_phrases = [
            'resonated with',
            'struck by',
            'particularly intrigued',
            'fascinated by',
            'impressed by'
        ]

        for pitch in self.pitches:
            # Check for episode references
            for pattern in episode_patterns:
                if re.search(pattern, pitch, re.IGNORECASE):
                    personalization['episode_references'] += 1
                    break

            # Check for audience references
            for pattern in audience_patterns:
                if re.search(pattern, pitch, re.IGNORECASE):
                    personalization['audience_references'] += 1
                    break

            # Find personal connection phrases
            for phrase in connection_phrases:
                if re.search(phrase, pitch, re.IGNORECASE):
                    personalization['personal_connection_phrases'].append(phrase)

            # Count host name mentions (Hi/Hey/Hello [Name])
            greeting_match = re.match(r'^(Hi|Hey|Hello|Dear)\s+(\w+)', pitch)
            if greeting_match:
                personalization['host_name_mentions'] += 1

        return personalization

    def analyze_value_proposition(self) -> Dict[str, Any]:
        """Analyze how pitches present value to the podcast."""
        value_prop = {
            'credential_mentions': [],
            'expertise_keywords': [],
            'benefit_phrases': [],
            'topic_suggestions': 0,
            'actionable_content_mentions': 0
        }

        credential_patterns = [
            r'licensed \w+',
            r'certified \w+',
            r'founder of',
            r'CEO of',
            r'author of',
            r'expert in',
            r'specializing in',
            r'\d+ years of experience',
            r'Chief \w+ Officer'
        ]

        benefit_keywords = [
            'value', 'insights', 'practical', 'actionable',
            'strategies', 'tips', 'advice', 'solutions',
            'expertise', 'experience', 'perspective'
        ]

        for pitch in self.pitches:
            # Find credentials
            for pattern in credential_patterns:
                matches = re.findall(pattern, pitch, re.IGNORECASE)
                value_prop['credential_mentions'].extend(matches)

            # Find expertise keywords
            for keyword in benefit_keywords:
                if keyword.lower() in pitch.lower():
                    value_prop['expertise_keywords'].append(keyword)

            # Check for topic suggestions
            if re.search(r'could (discuss|share|talk about|explore)', pitch, re.IGNORECASE):
                value_prop['topic_suggestions'] += 1

            # Check for actionable content
            if re.search(r'(practical|actionable|concrete|specific) (advice|tips|strategies|steps)', pitch, re.IGNORECASE):
                value_prop['actionable_content_mentions'] += 1

        return value_prop

    def analyze_call_to_action(self) -> Dict[str, Any]:
        """Analyze call-to-action patterns."""
        cta_analysis = {
            'cta_types': [],
            'urgency_level': [],
            'flexibility_mentions': 0
        }

        cta_patterns = {
            'soft': [
                r'would you be interested',
                r'let me know if',
                r'I\'d be happy to',
                r'would love to'
            ],
            'direct': [
                r'can we schedule',
                r'when would be a good time',
                r'please let me know'
            ],
            'flexible': [
                r'happy to (provide|discuss|share)',
                r'whatever way works best',
                r'at your convenience'
            ]
        }

        for pitch in self.pitches:
            # Categorize CTA type
            for cta_type, patterns in cta_patterns.items():
                for pattern in patterns:
                    if re.search(pattern, pitch, re.IGNORECASE):
                        cta_analysis['cta_types'].append(cta_type)
                        if cta_type == 'flexible':
                            cta_analysis['flexibility_mentions'] += 1
                        break

        return cta_analysis

    def generate_rubric(self) -> Dict[str, Any]:
        """Generate a comprehensive rubric based on analysis."""
        logger.info("Generating quality rubric from analysis...")

        structure = self.analyze_structure()
        personalization = self.analyze_personalization()
        value_prop = self.analyze_value_proposition()
        cta = self.analyze_call_to_action()

        # Calculate statistics
        avg_word_count = statistics.mean(structure['word_counts'])
        avg_paragraphs = statistics.mean(structure['paragraph_counts'])

        rubric = {
            "meta_information": {
                "total_pitches_analyzed": len(self.pitches),
                "analysis_date": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "source_file": self.pitch_file_path
            },

            "quality_dimensions": {
                "1_personalization": {
                    "weight": 0.25,
                    "criteria": {
                        "episode_reference": {
                            "description": "Mentions specific episode or recent content",
                            "frequency": f"{personalization['episode_references']}/{len(self.pitches)}",
                            "score_weight": 20,
                            "required": True
                        },
                        "host_greeting": {
                            "description": "Addresses host by name",
                            "frequency": f"{personalization['host_name_mentions']}/{len(self.pitches)}",
                            "score_weight": 10,
                            "required": True
                        },
                        "show_understanding": {
                            "description": "Demonstrates understanding of show's theme/audience",
                            "frequency": f"{personalization['audience_references']}/{len(self.pitches)}",
                            "score_weight": 15,
                            "required": True
                        },
                        "personal_connection": {
                            "description": "Shows genuine interest (resonated, fascinated, etc.)",
                            "common_phrases": list(set(personalization['personal_connection_phrases']))[:5],
                            "score_weight": 15,
                            "required": False
                        }
                    }
                },

                "2_value_proposition": {
                    "weight": 0.30,
                    "criteria": {
                        "guest_credentials": {
                            "description": "Clear presentation of guest's expertise and credentials",
                            "common_patterns": list(Counter(value_prop['credential_mentions']).most_common(5)),
                            "score_weight": 15,
                            "required": True
                        },
                        "specific_topics": {
                            "description": "Provides 2-3 specific topic suggestions",
                            "frequency": f"{value_prop['topic_suggestions']}/{len(self.pitches)}",
                            "score_weight": 20,
                            "required": True
                        },
                        "audience_benefit": {
                            "description": "Clear explanation of value to audience",
                            "key_terms": list(Counter(value_prop['expertise_keywords']).most_common(10)),
                            "score_weight": 15,
                            "required": True
                        },
                        "actionable_content": {
                            "description": "Promises practical, actionable insights",
                            "frequency": f"{value_prop['actionable_content_mentions']}/{len(self.pitches)}",
                            "score_weight": 10,
                            "required": False
                        }
                    }
                },

                "3_structure_clarity": {
                    "weight": 0.20,
                    "criteria": {
                        "optimal_length": {
                            "description": f"Pitch length between {int(avg_word_count*0.8)}-{int(avg_word_count*1.2)} words",
                            "target_range": [int(avg_word_count*0.8), int(avg_word_count*1.2)],
                            "average": int(avg_word_count),
                            "score_weight": 10,
                            "required": False
                        },
                        "paragraph_structure": {
                            "description": f"Well-organized with {int(avg_paragraphs)}-{int(avg_paragraphs)+2} paragraphs",
                            "target_range": [int(avg_paragraphs), int(avg_paragraphs)+2],
                            "score_weight": 10,
                            "required": False
                        },
                        "bullet_points": {
                            "description": "Uses bullet points or lists for topics",
                            "usage_rate": f"{structure['bullet_points_usage']}/{len(self.pitches)}",
                            "score_weight": 5,
                            "required": False
                        },
                        "readability": {
                            "description": "Clear, concise sentences without jargon",
                            "score_weight": 10,
                            "required": True
                        }
                    }
                },

                "4_professional_tone": {
                    "weight": 0.15,
                    "criteria": {
                        "appropriate_greeting": {
                            "description": "Professional yet friendly opening",
                            "score_weight": 5,
                            "required": True
                        },
                        "alignment_emphasis": {
                            "description": "Shows how guest aligns with show's mission",
                            "score_weight": 10,
                            "required": True
                        },
                        "respectful_closing": {
                            "description": "Professional, non-pushy call to action",
                            "score_weight": 10,
                            "required": True
                        }
                    }
                },

                "5_call_to_action": {
                    "weight": 0.10,
                    "criteria": {
                        "clear_ask": {
                            "description": "Clear request for guest appearance",
                            "score_weight": 10,
                            "required": True
                        },
                        "flexibility": {
                            "description": "Shows flexibility in scheduling/format",
                            "frequency": f"{cta['flexibility_mentions']}/{len(self.pitches)}",
                            "score_weight": 5,
                            "required": False
                        },
                        "next_steps": {
                            "description": "Offers clear next steps",
                            "score_weight": 5,
                            "required": True
                        }
                    }
                }
            },

            "scoring_guidelines": {
                "total_possible_score": 100,
                "passing_score": 75,
                "excellence_threshold": 90,
                "scoring_method": "Weighted sum of dimension scores",
                "dimension_weights": {
                    "personalization": "25%",
                    "value_proposition": "30%",
                    "structure_clarity": "20%",
                    "professional_tone": "15%",
                    "call_to_action": "10%"
                }
            },

            "common_success_patterns": {
                "opening_formula": "Greeting + Specific Episode Reference + Personal Connection",
                "middle_formula": "Guest Introduction + Credentials + Topic Alignment + Specific Value Props",
                "closing_formula": "Clear Ask + Flexibility + Next Steps",
                "most_common_cta_type": Counter(cta['cta_types']).most_common(1)[0] if cta['cta_types'] else "soft"
            },

            "red_flags_to_avoid": [
                "Generic greetings without host name",
                "No mention of specific episodes or show content",
                "Vague value propositions",
                "Overly long pitches (>500 words)",
                "Too pushy or salesy tone",
                "No clear topic suggestions",
                "Missing guest credentials",
                "No mention of audience benefit"
            ]
        }

        return rubric

    def save_analysis(self, output_dir: str = "airtable_exports"):
        """Save the complete analysis and rubric to files."""
        # Create output directory if it doesn't exist
        if not os.path.exists(output_dir):
            os.makedirs(output_dir)

        # Generate timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Load pitches first
        self.load_pitches()

        # Generate rubric
        rubric = self.generate_rubric()

        # Save rubric as JSON
        rubric_file = f"{output_dir}/pitch_quality_rubric_{timestamp}.json"
        with open(rubric_file, 'w', encoding='utf-8') as f:
            json.dump(rubric, f, indent=2, ensure_ascii=False)
        logger.info(f"Saved rubric to {rubric_file}")

        # Save human-readable report
        report_file = f"{output_dir}/pitch_analysis_report_{timestamp}.txt"
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("=" * 80 + "\n")
            f.write("SUCCESSFUL PITCH EMAIL ANALYSIS REPORT\n")
            f.write("=" * 80 + "\n\n")

            f.write(f"Analysis Date: {rubric['meta_information']['analysis_date']}\n")
            f.write(f"Total Pitches Analyzed: {rubric['meta_information']['total_pitches_analyzed']}\n")
            f.write(f"Source: {rubric['meta_information']['source_file']}\n\n")

            f.write("=" * 80 + "\n")
            f.write("QUALITY RUBRIC - KEY DIMENSIONS\n")
            f.write("=" * 80 + "\n\n")

            for dimension_key, dimension in rubric['quality_dimensions'].items():
                dimension_name = dimension_key.split('_', 1)[1].replace('_', ' ').title()
                f.write(f"\n{dimension_name} (Weight: {int(dimension['weight']*100)}%)\n")
                f.write("-" * 40 + "\n")

                for criteria_key, criteria in dimension['criteria'].items():
                    f.write(f"\n  • {criteria['description']}\n")
                    f.write(f"    Score Weight: {criteria['score_weight']} points\n")
                    f.write(f"    Required: {'Yes' if criteria['required'] else 'No'}\n")

                    if 'frequency' in criteria:
                        f.write(f"    Frequency in successful pitches: {criteria['frequency']}\n")
                    if 'common_patterns' in criteria:
                        f.write(f"    Common patterns: {', '.join([str(p[0]) for p in criteria['common_patterns'][:3]])}\n")
                    if 'key_terms' in criteria:
                        f.write(f"    Key terms: {', '.join([str(t[0]) for t in criteria['key_terms'][:5]])}\n")

            f.write("\n" + "=" * 80 + "\n")
            f.write("SUCCESS FORMULAS\n")
            f.write("=" * 80 + "\n\n")

            for formula_key, formula_value in rubric['common_success_patterns'].items():
                f.write(f"{formula_key.replace('_', ' ').title()}: {formula_value}\n")

            f.write("\n" + "=" * 80 + "\n")
            f.write("RED FLAGS TO AVOID\n")
            f.write("=" * 80 + "\n\n")

            for i, red_flag in enumerate(rubric['red_flags_to_avoid'], 1):
                f.write(f"{i}. {red_flag}\n")

            f.write("\n" + "=" * 80 + "\n")
            f.write("SCORING GUIDELINES\n")
            f.write("=" * 80 + "\n\n")

            f.write(f"Total Possible Score: {rubric['scoring_guidelines']['total_possible_score']}\n")
            f.write(f"Passing Score: {rubric['scoring_guidelines']['passing_score']}\n")
            f.write(f"Excellence Threshold: {rubric['scoring_guidelines']['excellence_threshold']}\n")
            f.write(f"\nScoring Method: {rubric['scoring_guidelines']['scoring_method']}\n\n")

            f.write("Dimension Weights:\n")
            for dim, weight in rubric['scoring_guidelines']['dimension_weights'].items():
                f.write(f"  • {dim.replace('_', ' ').title()}: {weight}\n")

        logger.info(f"Saved report to {report_file}")

        return rubric_file, report_file


def main():
    """Main function to run the pitch analysis."""
    try:
        # Path to the pitch emails file
        pitch_file = "airtable_exports/pitch_emails_20250924_202443.txt"

        # Initialize analyzer
        analyzer = PitchAnalyzer(pitch_file)

        # Run analysis and save results
        rubric_file, report_file = analyzer.save_analysis()

        print("\n" + "=" * 50)
        print("PITCH ANALYSIS COMPLETE")
        print("=" * 50)
        print(f"\nRubric saved to: {rubric_file}")
        print(f"Report saved to: {report_file}")
        print("\nYou can now use the rubric to score new pitches!")

        return rubric_file, report_file

    except Exception as e:
        logger.error(f"Error during analysis: {e}")
        raise


if __name__ == "__main__":
    main()