"""
Test that admin templates are correctly selected for admin/staff users

Author: Claude
Date: 2025-09-25
"""

from podcast_outreach.services.pitches.template_selector import (
    get_followup_template_id,
    get_initial_pitch_template_id
)


def test_template_selection():
    """Test the template selection logic for different user roles."""

    print("=" * 80)
    print("TESTING TEMPLATE SELECTION LOGIC")
    print("=" * 80)

    # Test data
    admin_user = {"role": "admin", "email": "admin@example.com"}
    staff_user = {"role": "staff", "email": "staff@example.com"}
    client_user = {"role": "client", "email": "client@example.com"}

    # Test initial pitch template selection
    print("\n1. INITIAL PITCH TEMPLATES:")
    print("-" * 40)

    admin_initial = get_initial_pitch_template_id(admin_user)
    print(f"Admin user -> {admin_initial}")
    assert admin_initial == 'admin_pitch_authority_v2', f"Expected admin_pitch_authority_v2, got {admin_initial}"

    staff_initial = get_initial_pitch_template_id(staff_user)
    print(f"Staff user -> {staff_initial}")
    assert staff_initial == 'admin_pitch_authority_v2', f"Expected admin_pitch_authority_v2, got {staff_initial}"

    client_initial = get_initial_pitch_template_id(client_user)
    print(f"Client user -> {client_initial}")
    assert client_initial == 'ai_pitch_authority_v2', f"Expected ai_pitch_authority_v2, got {client_initial}"

    print("[SUCCESS] Initial pitch templates correct!")

    # Test follow-up template selection
    print("\n2. FOLLOW-UP TEMPLATES:")
    print("-" * 40)

    follow_up_types = ['follow_up_1', 'follow_up_2', 'follow_up_3', 'follow_up_4']

    for pitch_type in follow_up_types:
        print(f"\n{pitch_type}:")

        admin_template = get_followup_template_id(pitch_type, admin_user)
        expected_admin = f'admin_{pitch_type.replace("_4", "_breakup") if pitch_type == "follow_up_4" else pitch_type.replace("follow_up", "follow_up")}'
        expected_admin = expected_admin.replace('follow_up_1', 'follow_up_gentle')
        expected_admin = expected_admin.replace('follow_up_2', 'follow_up_value')
        expected_admin = expected_admin.replace('follow_up_3', 'follow_up_urgent')
        expected_admin = expected_admin.replace('follow_up_breakup', 'follow_up_breakup')
        expected_admin = 'admin_' + expected_admin.replace('admin_follow_up', 'follow_up')

        # Simpler expectation
        if pitch_type == 'follow_up_1':
            expected_admin = 'admin_follow_up_gentle'
        elif pitch_type == 'follow_up_2':
            expected_admin = 'admin_follow_up_value'
        elif pitch_type == 'follow_up_3':
            expected_admin = 'admin_follow_up_urgent'
        elif pitch_type == 'follow_up_4':
            expected_admin = 'admin_follow_up_breakup'

        print(f"  Admin -> {admin_template}")
        assert admin_template == expected_admin, f"Expected {expected_admin}, got {admin_template}"

        client_template = get_followup_template_id(pitch_type, client_user)
        if pitch_type == 'follow_up_1':
            expected_client = 'follow_up_gentle'
        elif pitch_type == 'follow_up_2':
            expected_client = 'follow_up_value'
        elif pitch_type == 'follow_up_3':
            expected_client = 'follow_up_urgent'
        elif pitch_type == 'follow_up_4':
            expected_client = 'follow_up_breakup'

        print(f"  Client -> {client_template}")
        assert client_template == expected_client, f"Expected {expected_client}, got {client_template}"

    print("\n[SUCCESS] Follow-up templates correct!")

    # Test with explicit template request (should override role-based selection)
    print("\n3. EXPLICIT TEMPLATE OVERRIDE:")
    print("-" * 40)

    # Admin requesting a specific template
    explicit_template = get_followup_template_id(
        'follow_up_1',
        admin_user,
        requested_template_id='custom_template_xyz'
    )
    print(f"Admin with explicit request -> {explicit_template}")
    assert explicit_template == 'custom_template_xyz', f"Expected custom_template_xyz, got {explicit_template}"

    print("[SUCCESS] Explicit template override works!")

    print("\n" + "=" * 80)
    print("ALL TESTS PASSED!")
    print("=" * 80)


if __name__ == "__main__":
    test_template_selection()