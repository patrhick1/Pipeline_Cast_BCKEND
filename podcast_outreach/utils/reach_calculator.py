"""
Utility functions for calculating reach ranges and categories.
"""
from typing import Tuple, Optional
import math

def calculate_reach_range(total_reach: Optional[int]) -> Tuple[Optional[int], Optional[int], Optional[str]]:
    """
    Calculate a min/max range and category based on total reach.
    
    The range provides a realistic estimate accounting for:
    - Podcast metrics are often estimates
    - Social followers can fluctuate
    - Some platforms provide rounded numbers
    
    Args:
        total_reach: The calculated total reach value
        
    Returns:
        Tuple of (min_reach, max_reach, category)
    """
    if not total_reach or total_reach <= 0:
        return None, None, "Unknown"
    
    # Calculate range based on order of magnitude
    # Smaller audiences get tighter ranges, larger ones get wider ranges
    
    if total_reach < 1000:
        # Nano: <1K - Very tight range (±10%)
        variance = 0.10
        min_reach = int(total_reach * (1 - variance))
        max_reach = int(total_reach * (1 + variance))
        category = "Nano"
        
    elif total_reach < 10000:
        # Micro: 1K-10K - Tight range (±15%)
        variance = 0.15
        min_reach = int(total_reach * (1 - variance))
        max_reach = int(total_reach * (1 + variance))
        category = "Micro"
        
    elif total_reach < 50000:
        # Mid-tier: 10K-50K - Moderate range (±20%)
        variance = 0.20
        min_reach = int(total_reach * (1 - variance))
        max_reach = int(total_reach * (1 + variance))
        category = "Mid-tier"
        
    elif total_reach < 100000:
        # Upper Mid-tier: 50K-100K - Wider range (±25%)
        variance = 0.25
        min_reach = int(total_reach * (1 - variance))
        max_reach = int(total_reach * (1 + variance))
        category = "Mid-tier"
        
    elif total_reach < 500000:
        # Macro: 100K-500K - Wide range (±30%)
        variance = 0.30
        min_reach = int(total_reach * (1 - variance))
        max_reach = int(total_reach * (1 + variance))
        category = "Macro"
        
    elif total_reach < 1000000:
        # Upper Macro: 500K-1M - Very wide range (±35%)
        variance = 0.35
        min_reach = int(total_reach * (1 - variance))
        max_reach = int(total_reach * (1 + variance))
        category = "Macro"
        
    else:
        # Mega: >1M - Widest range (±40%)
        variance = 0.40
        min_reach = int(total_reach * (1 - variance))
        max_reach = int(total_reach * (1 + variance))
        category = "Mega"
    
    # Round to nice numbers for better UX
    min_reach = round_to_nice_number(min_reach)
    max_reach = round_to_nice_number(max_reach)
    
    # Ensure min and max are different - if they're the same after rounding,
    # adjust them to create a meaningful range
    if min_reach == max_reach:
        if total_reach < 100:
            # For very small numbers, use a fixed small range
            min_reach = max(0, min_reach - 25)
            max_reach = min_reach + 50
        elif total_reach < 1000:
            # For small numbers, ensure at least 100 spread
            min_reach = max(0, min_reach - 50)
            max_reach = min_reach + 100
        elif total_reach < 10000:
            # For medium numbers, ensure at least 500 spread
            min_reach = max(0, min_reach - 250)
            max_reach = min_reach + 500
        else:
            # For larger numbers, ensure at least 10% spread
            spread = int(total_reach * 0.1)
            min_reach = max(0, min_reach - spread // 2)
            max_reach = min_reach + spread
    
    return min_reach, max_reach, category


def round_to_nice_number(num: int) -> int:
    """
    Round a number to a "nice" value for display.
    
    Examples:
        1234 -> 1200
        12345 -> 12000
        123456 -> 120000
        1234567 -> 1200000
    """
    if num < 1000:
        # Round to nearest 50 for small numbers
        return round(num / 50) * 50
    elif num < 10000:
        # Round to nearest 100
        return round(num / 100) * 100
    elif num < 100000:
        # Round to nearest 1000
        return round(num / 1000) * 1000
    elif num < 1000000:
        # Round to nearest 5000
        return round(num / 5000) * 5000
    else:
        # Round to nearest 10000
        return round(num / 10000) * 10000


def format_reach_range(min_reach: Optional[int], max_reach: Optional[int]) -> str:
    """
    Format a reach range for display.
    
    Examples:
        (1000, 2000) -> "1K - 2K"
        (10000, 15000) -> "10K - 15K"
        (100000, 150000) -> "100K - 150K"
        (1000000, 1500000) -> "1M - 1.5M"
    """
    if min_reach is None or max_reach is None:
        return "Unknown"
    
    def format_number(num: int) -> str:
        if num >= 1000000:
            if num % 1000000 == 0:
                return f"{num // 1000000}M"
            else:
                return f"{num / 1000000:.1f}M"
        elif num >= 1000:
            if num % 1000 == 0:
                return f"{num // 1000}K"
            else:
                return f"{num / 1000:.1f}K"
        else:
            return str(num)
    
    return f"{format_number(min_reach)} - {format_number(max_reach)}"


def get_reach_category_color(category: str) -> str:
    """
    Get a color code for reach category (for frontend styling).
    
    Returns hex color code.
    """
    colors = {
        "Nano": "#9CA3AF",      # Gray
        "Micro": "#60A5FA",     # Light Blue
        "Mid-tier": "#34D399",  # Green
        "Macro": "#F59E0B",     # Orange
        "Mega": "#EF4444",      # Red
        "Unknown": "#D1D5DB"    # Light Gray
    }
    return colors.get(category, "#D1D5DB")


def get_reach_category_description(category: str) -> str:
    """
    Get a description for each reach category.
    """
    descriptions = {
        "Nano": "Small but highly engaged audience (< 1K reach)",
        "Micro": "Niche audience with strong engagement (1K - 10K reach)",
        "Mid-tier": "Established audience with good reach (10K - 100K reach)",
        "Macro": "Large audience with significant influence (100K - 1M reach)",
        "Mega": "Massive audience with broad reach (> 1M reach)",
        "Unknown": "Reach data not available"
    }
    return descriptions.get(category, "Reach data not available")


# Example usage and testing
if __name__ == "__main__":
    # Test different reach values
    test_values = [
        500,      # Nano
        1500,     # Micro
        15000,    # Mid-tier
        75000,    # Mid-tier (upper)
        250000,   # Macro
        750000,   # Macro (upper)
        1500000,  # Mega
        None      # Unknown
    ]
    
    for value in test_values:
        min_reach, max_reach, category = calculate_reach_range(value)
        range_str = format_reach_range(min_reach, max_reach)
        color = get_reach_category_color(category)
        description = get_reach_category_description(category)
        
        print(f"\nTotal Reach: {value}")
        print(f"  Range: {range_str}")
        print(f"  Category: {category}")
        print(f"  Color: {color}")
        print(f"  Description: {description}")