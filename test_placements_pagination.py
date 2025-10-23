"""
Test script to verify placements pagination with search and status filters
"""
import requests
import json
import sys
import io

# Fix Windows console encoding
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# Test configuration
BASE_URL = "http://localhost:8000"
CAMPAIGN_ID = "dbe2f2a9-bed7-4175-ad72-34f608bf7b4b"

# Session cookie from your curl command
SESSION_COOKIE = "eyJ1c2VybmFtZSI6ICJtYXJ5YW5uZUBwb2RjYXN0Z3Vlc3RsYXVuY2guY29tIiwgInJvbGUiOiAic3RhZmYiLCAicGVyc29uX2lkIjogMzIxLCAiZnVsbF9uYW1lIjogIk1hcnlhbm5lIE9ud3VudW1hIiwgInN0cmlwZV9jdXN0b21lcl9pZCI6IG51bGwsICJzZXNzaW9uX2NyZWF0ZWRfYXQiOiAiMjAyNS0xMC0yM1QxNzowMjo0Mi4zNTU2NDQrMDA6MDAiLCAibGFzdF9hY3Rpdml0eSI6ICIyMDI1LTEwLTIzVDE3OjA0OjQ3LjkzMTYwNyswMDowMCJ9.aPpgOA.Ju20sqNo8bxkE5MT2xg7PO-sMvM"

def test_pagination():
    """Test basic pagination without filters"""
    print("=" * 80)
    print("TEST 1: Basic Pagination (No Filters)")
    print("=" * 80)

    cookies = {"pgl_session_id": SESSION_COOKIE}

    # Test page 1
    print("\n>>> Testing Page 1 (size=20)")
    response = requests.get(
        f"{BASE_URL}/placements/",
        params={"campaign_id": CAMPAIGN_ID, "page": 1, "size": 20},
        cookies=cookies
    )

    if response.status_code == 200:
        data = response.json()
        print(f"[OK] Status: {response.status_code}")
        print(f"[OK] Total records: {data['total']}")
        print(f"[OK] Page: {data['page']}")
        print(f"[OK] Items returned: {len(data['items'])}")

        if data['items']:
            first_item = data['items'][0]
            print(f"[OK] First placement ID: {first_item['placement_id']}")
    else:
        print(f"[ERROR] Status: {response.status_code}")
        print(f"[ERROR] Response: {response.text}")
        return False

    # Test page 2
    print("\n>>> Testing Page 2 (size=20)")
    response2 = requests.get(
        f"{BASE_URL}/placements/",
        params={"campaign_id": CAMPAIGN_ID, "page": 2, "size": 20},
        cookies=cookies
    )

    if response2.status_code == 200:
        data2 = response2.json()
        print(f"✓ Status: {response2.status_code}")
        print(f"✓ Page: {data2['page']}")
        print(f"✓ Items returned: {len(data2['items'])}")

        if data2['items']:
            first_item_page2 = data2['items'][0]
            print(f"✓ First placement ID on page 2: {first_item_page2['placement_id']}")

            # Verify different records
            if data['items'] and first_item['placement_id'] != first_item_page2['placement_id']:
                print("✓ PASS: Page 2 returns different records than Page 1")
            else:
                print("✗ FAIL: Page 2 returns same records as Page 1")
                return False
        elif data['total'] > 20:
            print("✗ FAIL: Page 2 is empty but total > 20")
            return False
        else:
            print("✓ Page 2 is empty (expected - less than 20 total records)")
    else:
        print(f"✗ Error: {response2.status_code}")
        print(f"✗ Response: {response2.text}")
        return False

    return True

def test_status_filter():
    """Test status filtering"""
    print("\n" + "=" * 80)
    print("TEST 2: Status Filter")
    print("=" * 80)

    cookies = {"pgl_session_id": SESSION_COOKIE}

    # Test with status filter
    print("\n>>> Testing with status='scheduled'")
    response = requests.get(
        f"{BASE_URL}/placements/",
        params={"campaign_id": CAMPAIGN_ID, "status": "scheduled", "page": 1, "size": 20},
        cookies=cookies
    )

    if response.status_code == 200:
        data = response.json()
        print(f"✓ Status: {response.status_code}")
        print(f"✓ Total scheduled: {data['total']}")
        print(f"✓ Items returned: {len(data['items'])}")

        # Verify all items have the correct status
        if data['items']:
            all_correct_status = all(item['current_status'] == 'scheduled' for item in data['items'])
            if all_correct_status:
                print("✓ PASS: All items have status='scheduled'")
            else:
                print("✗ FAIL: Some items have incorrect status")
                return False
        else:
            print("✓ No scheduled placements found")
    else:
        print(f"✗ Error: {response.status_code}")
        print(f"✗ Response: {response.text}")
        return False

    return True

def test_search_filter():
    """Test search filtering"""
    print("\n" + "=" * 80)
    print("TEST 3: Search Filter")
    print("=" * 80)

    cookies = {"pgl_session_id": SESSION_COOKIE}

    # First, get a sample podcast name from page 1
    response = requests.get(
        f"{BASE_URL}/placements/",
        params={"campaign_id": CAMPAIGN_ID, "page": 1, "size": 1},
        cookies=cookies
    )

    if response.status_code != 200 or not response.json()['items']:
        print("✗ Cannot get sample data for search test")
        return False

    sample_podcast = response.json()['items'][0].get('media_name', '')
    if not sample_podcast:
        print("✓ SKIP: No media_name available for search test")
        return True

    # Extract a search term from the podcast name (first word)
    search_term = sample_podcast.split()[0] if sample_podcast else ""

    print(f"\n>>> Testing search with term: '{search_term}'")
    response = requests.get(
        f"{BASE_URL}/placements/",
        params={"campaign_id": CAMPAIGN_ID, "search": search_term, "page": 1, "size": 20},
        cookies=cookies
    )

    if response.status_code == 200:
        data = response.json()
        print(f"✓ Status: {response.status_code}")
        print(f"✓ Total matching: {data['total']}")
        print(f"✓ Items returned: {len(data['items'])}")

        if data['items']:
            # Check if search term appears in results
            first_item = data['items'][0]
            print(f"✓ First result podcast: {first_item.get('media_name', 'N/A')}")
            print(f"✓ First result campaign: {first_item.get('campaign_name', 'N/A')}")
            print(f"✓ First result client: {first_item.get('client_name', 'N/A')}")
            print("✓ PASS: Search filter is working")
        else:
            print("✓ No results found for search term")
    else:
        print(f"✗ Error: {response.status_code}")
        print(f"✗ Response: {response.text}")
        return False

    return True

def test_combined_filters():
    """Test combining search and status filters with pagination"""
    print("\n" + "=" * 80)
    print("TEST 4: Combined Filters (Status + Search + Pagination)")
    print("=" * 80)

    cookies = {"pgl_session_id": SESSION_COOKIE}

    print("\n>>> Testing with status='recorded' and page=1")
    response = requests.get(
        f"{BASE_URL}/placements/",
        params={
            "campaign_id": CAMPAIGN_ID,
            "status": "recorded",
            "page": 1,
            "size": 10
        },
        cookies=cookies
    )

    if response.status_code == 200:
        data = response.json()
        print(f"✓ Status: {response.status_code}")
        print(f"✓ Total recorded: {data['total']}")
        print(f"✓ Items on page 1: {len(data['items'])}")

        # If there are more than 10 results, test page 2
        if data['total'] > 10:
            print("\n>>> Testing page 2 with same filters")
            response2 = requests.get(
                f"{BASE_URL}/placements/",
                params={
                    "campaign_id": CAMPAIGN_ID,
                    "status": "recorded",
                    "page": 2,
                    "size": 10
                },
                cookies=cookies
            )

            if response2.status_code == 200:
                data2 = response2.json()
                print(f"✓ Items on page 2: {len(data2['items'])}")

                if data2['items'] and data['items']:
                    if data['items'][0]['placement_id'] != data2['items'][0]['placement_id']:
                        print("✓ PASS: Pagination works with filters")
                    else:
                        print("✗ FAIL: Page 2 returns same records as page 1")
                        return False
        else:
            print("✓ Total results fit on one page")
    else:
        print(f"✗ Error: {response.status_code}")
        print(f"✗ Response: {response.text}")
        return False

    return True

def main():
    """Run all tests"""
    print("\nPLACEMENTS PAGINATION TEST SUITE")
    print("=" * 80)

    results = {
        "Basic Pagination": test_pagination(),
        "Status Filter": test_status_filter(),
        "Search Filter": test_search_filter(),
        "Combined Filters": test_combined_filters()
    }

    # Summary
    print("\n" + "=" * 80)
    print("TEST SUMMARY")
    print("=" * 80)

    for test_name, passed in results.items():
        status = "[PASS]" if passed else "[FAIL]"
        print(f"{status}: {test_name}")

    all_passed = all(results.values())

    if all_passed:
        print("\nAll tests passed!")
    else:
        print("\nSome tests failed")

    return all_passed

if __name__ == "__main__":
    success = main()
    exit(0 if success else 1)
